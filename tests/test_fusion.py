"""Fusion hand-values (Phase 7, ADR 021; docs/algorithms/fusion.md)."""

from __future__ import annotations

import uuid
from fractions import Fraction

import pytest

from atlas.retrieval.fusion import reciprocal_rank_fusion, weighted_fusion

A = uuid.UUID("aaaaaaaa-0000-0000-0000-00000000000a")
B = uuid.UUID("bbbbbbbb-0000-0000-0000-00000000000b")
C = uuid.UUID("cccccccc-0000-0000-0000-00000000000c")
D = uuid.UUID("dddddddd-0000-0000-0000-00000000000d")


def test_rrf_hand_computed_k60() -> None:
    # Lexical [A, B, C], semantic [B, D, A]: ranks are 1-based positions.
    fused = reciprocal_rank_fusion([[A, B, C], [B, D, A]], k=60)
    scores = dict(fused)
    assert scores[A] == pytest.approx(float(Fraction(1, 61) + Fraction(1, 63)))
    assert scores[B] == pytest.approx(float(Fraction(1, 62) + Fraction(1, 61)))
    assert scores[C] == pytest.approx(float(Fraction(1, 63)))
    assert scores[D] == pytest.approx(float(Fraction(1, 62)))
    # B > A (both lists, better ranks); D (sem-only rank 2) > C (lex-only rank 3).
    assert [doc for doc, _ in fused] == [B, A, D, C]


def test_rrf_k1_sharpens_top_ranks() -> None:
    fused = dict(reciprocal_rank_fusion([[A, B, C], [B, D, A]], k=1))
    assert fused[B] == pytest.approx(float(Fraction(5, 6)))
    assert fused[A] == pytest.approx(float(Fraction(3, 4)))
    assert fused[D] == pytest.approx(float(Fraction(1, 3)))
    assert fused[C] == pytest.approx(0.25)


def test_rrf_document_in_one_list_only() -> None:
    fused = reciprocal_rank_fusion([[A], [B]], k=60)
    assert [doc for doc, _ in fused] == [A, B]
    assert all(score == pytest.approx(1 / 61) for _, score in fused)


def test_rrf_empty_lists() -> None:
    assert reciprocal_rank_fusion([], k=60) == []
    assert reciprocal_rank_fusion([[], []], k=60) == []
    single = reciprocal_rank_fusion([[A]], k=60)
    assert [doc for doc, _ in single] == [A]
    assert single[0][1] == pytest.approx(1 / 61)


def test_rrf_duplicate_in_one_list_counts_once_at_best_rank() -> None:
    fused = dict(reciprocal_rank_fusion([[A, B, A]], k=60))
    assert fused[A] == pytest.approx(1 / 61)
    assert fused[B] == pytest.approx(1 / 62)


def test_rrf_negative_k_rejected() -> None:
    with pytest.raises(ValueError, match="k"):
        reciprocal_rank_fusion([[A]], k=-1)


def test_weighted_hand_computed_equal_weights_tie() -> None:
    fused = weighted_fusion([(A, 10.0), (B, 5.0)], [(B, 0.8), (A, 0.2)])
    assert [doc for doc, _ in fused] == [A, B]  # 0.5 == 0.5, UUID tie-break
    assert all(score == pytest.approx(0.5) for _, score in fused)


def test_weighted_pure_lexical_and_pure_semantic() -> None:
    lex = [(A, 10.0), (B, 5.0)]
    sem = [(B, 0.8), (A, 0.2)]
    assert [d for d, _ in weighted_fusion(lex, sem, lexical_weight=1.0, semantic_weight=0.0)] == [
        A,
        B,
    ]
    assert [d for d, _ in weighted_fusion(lex, sem, lexical_weight=0.0, semantic_weight=1.0)] == [
        B,
        A,
    ]


def test_weighted_constant_list_normalizes_to_one() -> None:
    fused = dict(weighted_fusion([(A, 3.0), (B, 3.0)], [], lexical_weight=1.0, semantic_weight=0.0))
    assert fused == {A: 1.0, B: 1.0}


def test_weighted_missing_retriever_contributes_zero() -> None:
    fused = dict(weighted_fusion([(A, 2.0)], [(B, 9.0)], lexical_weight=0.6, semantic_weight=0.4))
    # Each doc is alone in its list -> norm 1.0 in its own retriever.
    assert fused[A] == pytest.approx(0.6)
    assert fused[B] == pytest.approx(0.4)


def test_weighted_empty() -> None:
    assert weighted_fusion([], []) == []
    single = weighted_fusion([(A, 1.0)], [])
    assert [doc for doc, _ in single] == [A]
    assert single[0][1] == pytest.approx(0.5)


def test_weighted_rejects_bad_weights() -> None:
    with pytest.raises(ValueError, match="weights"):
        weighted_fusion([(A, 1.0)], [], lexical_weight=-0.1)
    with pytest.raises(ValueError, match="weight"):
        weighted_fusion([(A, 1.0)], [], lexical_weight=0.0, semantic_weight=0.0)
