"""Paired significance testing between two systems (Phase 5, ADR 012).

Both tests are paired over the *same* queries - the only honest
comparison when two methods see the same query set. Neither needs
scipy: the bootstrap resamples queries with replacement; the
permutation test flips the sign of each per-query difference with a
seeded RNG. Both are deterministic given the seed.

- :func:`paired_bootstrap_ci`: percentile CI of the mean difference
  (B resamples, seed defaults to 20261218).
- :func:`sign_flip_permutation`: two-sided p-value; the null
  distribution is every sign assignment equally likely (2^n, enumerated
  for n <= 20, otherwise sampled). A p-value of exactly 0 means the
  observed effect exceeded every null sample - report it as a bound.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["BootstrapResult", "PermutationResult", "paired_bootstrap_ci", "sign_flip_permutation"]

DEFAULT_SEED = 20261218
_EXACT_LIMIT = 20  # enumerate all 2^n sign flips up to this many queries


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    """Percentile bootstrap of the mean paired difference (a - b)."""

    mean_diff: float
    ci_low: float
    ci_high: float
    bootstrap_samples: int
    num_queries: int
    seed: int


@dataclass(frozen=True, slots=True)
class PermutationResult:
    """Two-sided sign-flip permutation p-value for mean paired difference."""

    mean_diff: float
    p_value: float
    exact: bool  # True: every 2^n assignment enumerated; False: sampled
    null_assignments: int
    num_queries: int
    seed: int


def _differences(a: Sequence[float], b: Sequence[float]) -> list[float]:
    if len(a) != len(b):
        raise ValueError(f"paired inputs must have equal length, got {len(a)} vs {len(b)}")
    if not a:
        raise ValueError("paired inputs must not be empty")
    return [x - y for x, y in zip(a, b, strict=True)]


def paired_bootstrap_ci(
    a: Sequence[float],
    b: Sequence[float],
    *,
    confidence: float = 0.95,
    samples: int = 2000,
    seed: int = DEFAULT_SEED,
) -> BootstrapResult:
    """Percentile CI of the mean difference of paired per-query values.

    Resamples query indices with replacement ``samples`` times; the CI
    is the ``alpha/2`` and ``1 - alpha/2`` percentiles (linear
    interpolation) of the bootstrap means.
    """
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must be within (0, 1), got {confidence}")
    if samples < 1:
        raise ValueError(f"samples must be >= 1, got {samples}")
    diffs = _differences(a, b)
    n = len(diffs)
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(samples):
        draw = [diffs[rng.randrange(n)] for _ in range(n)]
        means.append(math.fsum(draw) / n)
    means.sort()

    def pct(p: float) -> float:
        pos = (len(means) - 1) * p
        low = math.floor(pos)
        high = math.ceil(pos)
        if low == high:
            return means[low]
        return means[low] + (means[high] - means[low]) * (pos - low)

    alpha = (1.0 - confidence) / 2.0
    return BootstrapResult(
        mean_diff=math.fsum(diffs) / n,
        ci_low=pct(alpha),
        ci_high=pct(1.0 - alpha),
        bootstrap_samples=samples,
        num_queries=n,
        seed=seed,
    )


def sign_flip_permutation(
    a: Sequence[float],
    b: Sequence[float],
    *,
    samples: int = 10000,
    seed: int = DEFAULT_SEED,
) -> PermutationResult:
    """Two-sided sign-flip permutation test on the mean paired difference.

    Null hypothesis: the sign of each query's difference is arbitrary.
    For n <= 20 every 2^n assignment is enumerated (exact p-value);
    beyond that, ``samples`` random sign assignments are drawn. The
    two-sided p-value counts assignments whose |mean| is at least the
    observed |mean|, over all assignments (including the observed one).
    """
    if samples < 1:
        raise ValueError(f"samples must be >= 1, got {samples}")
    diffs = _differences(a, b)
    n = len(diffs)
    observed = math.fsum(diffs) / n

    assignments = 0
    at_least = 0
    if n <= _EXACT_LIMIT:
        assignments = 2**n
        for signs in itertools.product((-1, 1), repeat=n):
            value = math.fsum(sign * d for sign, d in zip(signs, diffs, strict=True)) / n
            if abs(value) >= abs(observed) - 1e-15:
                at_least += 1
        exact = True
    else:
        rng = random.Random(seed)
        assignments = samples
        for _ in range(samples):
            value = math.fsum(d if rng.random() < 0.5 else -d for d in diffs) / n
            if abs(value) >= abs(observed) - 1e-15:
                at_least += 1
        exact = False
    return PermutationResult(
        mean_diff=observed,
        p_value=at_least / assignments,
        exact=exact,
        null_assignments=assignments,
        num_queries=n,
        seed=seed,
    )
