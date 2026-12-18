"""Tests for paired significance testing (Phase 5, ADR 012 section 7).

Hand-computed cases pin the arithmetic; the permutation test enumerates
every sign assignment for small n, so its p-values are exact and can be
written down (e.g. n=2, differences [1, 1]: the four assignments give
means 1, 0, 0, -1; two reach |1|, so p = 2/4 = 0.5).
"""

from __future__ import annotations

import pytest

from atlas.evaluation.stats import (
    DEFAULT_SEED,
    paired_bootstrap_ci,
    sign_flip_permutation,
)


def test_bootstrap_hand_computed_constant_differences() -> None:
    # a - b = [1, 1]: every resample of two draws has mean exactly 1,
    # so the percentile CI collapses to the point [1, 1].
    result = paired_bootstrap_ci([2.0, 2.0], [1.0, 1.0], samples=50)
    assert result.mean_diff == 1.0
    assert result.ci_low == 1.0
    assert result.ci_high == 1.0
    assert result.num_queries == 2


def test_bootstrap_is_seeded_and_deterministic() -> None:
    a = [0.9, 0.7, 0.8, 0.6, 1.0]
    b = [0.5, 0.5, 0.6, 0.6, 0.4]
    first = paired_bootstrap_ci(a, b, samples=500)
    second = paired_bootstrap_ci(a, b, samples=500)
    assert first == second  # same seed -> identical CI
    other = paired_bootstrap_ci(a, b, samples=500, seed=999)
    assert other != first  # a different seed resamples differently
    # A clear win: the CI must not straddle zero.
    assert first.ci_low > 0.0


def test_bootstrap_confidence_widens_interval() -> None:
    a = [0.9, 0.7, 0.8, 0.6, 1.0, 0.5]
    b = [0.5, 0.5, 0.6, 0.6, 0.4, 0.5]
    narrow = paired_bootstrap_ci(a, b, confidence=0.8, samples=500)
    wide = paired_bootstrap_ci(a, b, confidence=0.99, samples=500)
    assert narrow.ci_low >= wide.ci_low
    assert narrow.ci_high <= wide.ci_high
    assert wide.ci_low < narrow.ci_low or wide.ci_high > narrow.ci_high


def test_permutation_exact_p_for_two_perfect_queries() -> None:
    # n = 2, differences [1, 1]. Sign assignments give means
    # (1+1)/2=1, (1-1)/2=0, (-1+1)/2=0, (-1-1)/2=-1. Two reach |1|,
    # so the exact two-sided p-value is 2/4 = 0.5.
    result = sign_flip_permutation([1.0, 1.0], [0.0, 0.0])
    assert result.exact is True
    assert result.null_assignments == 4
    assert result.p_value == 0.5
    assert result.mean_diff == 1.0


def test_permutation_exact_p_for_ten_identical_wins() -> None:
    # n = 10, differences all 1: only the all-plus and all-minus
    # assignments reach |mean| = 1, so p = 2 / 2^10 = 0.001953125.
    result = sign_flip_permutation([1.0] * 10, [0.0] * 10)
    assert result.exact is True
    assert result.null_assignments == 1024
    assert result.p_value == pytest.approx(2 / 1024)


def test_permutation_identical_systems_gives_p_one() -> None:
    values = [0.5, 0.25, 0.75, 0.1]
    result = sign_flip_permutation(values, values)
    assert result.mean_diff == 0.0
    assert result.p_value == 1.0


def test_permutation_sampled_mode_beyond_exact_limit() -> None:
    # n = 21 > 20: assignments are sampled, not enumerated.
    a = [0.9, 0.8, 0.7, 0.6, 0.5] * 4 + [0.95]
    b = [0.4, 0.4, 0.4, 0.4, 0.4] * 4 + [0.4]
    result = sign_flip_permutation(a, b, samples=2000)
    assert result.exact is False
    assert result.null_assignments == 2000
    assert 0.0 <= result.p_value <= 1.0
    # Seeded: the same inputs give the same p-value.
    again = sign_flip_permutation(a, b, samples=2000)
    assert again == result


def test_permutation_is_symmetric_under_swap() -> None:
    a = [0.9, 0.7, 0.8]
    b = [0.5, 0.5, 0.6]
    forward = sign_flip_permutation(a, b)
    backward = sign_flip_permutation(b, a)
    assert forward.mean_diff == pytest.approx(-backward.mean_diff)
    assert forward.p_value == backward.p_value


def test_default_seed_is_documented() -> None:
    assert DEFAULT_SEED == 20261218


def test_input_validation() -> None:
    with pytest.raises(ValueError, match="equal length"):
        paired_bootstrap_ci([1.0], [1.0, 2.0])
    with pytest.raises(ValueError, match="empty"):
        paired_bootstrap_ci([], [])
    with pytest.raises(ValueError, match="confidence"):
        paired_bootstrap_ci([1.0], [0.0], confidence=1.5)
    with pytest.raises(ValueError, match="samples"):
        paired_bootstrap_ci([1.0], [0.0], samples=0)
    with pytest.raises(ValueError, match="samples"):
        sign_flip_permutation([1.0], [0.0], samples=0)
