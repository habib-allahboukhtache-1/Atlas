"""Reranker tests (Phase 7): fake scorer only; real model is ADR-gated."""

from __future__ import annotations

import importlib.util
import uuid

import pytest

from atlas.ranking.rerank import (
    CrossEncoderReranker,
    FakeReranker,
    RerankCandidate,
    rerank_top_n,
)

A = uuid.UUID("aaaaaaaa-0000-0000-0000-00000000000a")
B = uuid.UUID("bbbbbbbb-0000-0000-0000-00000000000b")
C = uuid.UUID("cccccccc-0000-0000-0000-00000000000c")
D = uuid.UUID("dddddddd-0000-0000-0000-00000000000d")


def test_fake_reranker_orders_by_overlap() -> None:
    reranker = FakeReranker()
    scores = reranker.score(
        "telescope galaxy survey",
        [
            "telescope galaxy survey results",
            "telescope only here",
            "completely unrelated words",
            "survey survey survey galaxy telescope",
        ],
    )
    assert scores[0] > scores[1] > scores[2]
    assert scores[3] > scores[0]  # repeated terms help via 1+ln(1+tf)
    assert reranker.model_name == "fake-word-overlap"


def test_fake_reranker_empty_query_and_texts() -> None:
    reranker = FakeReranker()
    assert reranker.score("", ["anything"]) == [0.0]
    assert reranker.score("query", []) == []


def test_rerank_top_n_rescores_head_and_keeps_tail() -> None:
    candidates = [
        RerankCandidate(doc=A, text="telescope", prior_score=0.03, prior_rank=1),
        RerankCandidate(doc=B, text="telescope galaxy survey", prior_score=0.02, prior_rank=2),
        RerankCandidate(doc=C, text="unrelated", prior_score=0.01, prior_rank=3),
        RerankCandidate(doc=D, text="telescope galaxy", prior_score=0.005, prior_rank=4),
    ]
    out = rerank_top_n("telescope galaxy survey", candidates, FakeReranker(), top_n=2)
    # B overtakes A inside the rescored head; C/D keep prior order after.
    assert [c.doc for c in out] == [B, A, C, D]
    assert out[0].rerank_score is not None and out[0].rerank_score > (out[1].rerank_score or 0.0)
    assert out[2].rerank_score is None and out[3].rerank_score is None
    assert out[0].prior_rank == 2 and out[0].prior_score == 0.02


def test_rerank_top_n_larger_than_candidates_and_empty() -> None:
    candidates = [RerankCandidate(doc=A, text="telescope", prior_score=0.03, prior_rank=1)]
    out = rerank_top_n("telescope", candidates, FakeReranker(), top_n=20)
    assert [c.doc for c in out] == [A]
    assert rerank_top_n("telescope", [], FakeReranker(), top_n=5) == []


def test_rerank_top_n_rejects_nonpositive() -> None:
    with pytest.raises(ValueError, match="top_n"):
        rerank_top_n("q", [], FakeReranker(), top_n=0)


@pytest.mark.skipif(
    importlib.util.find_spec("sentence_transformers") is not None,
    reason="only tested where the semantic extra is absent",
)
def test_cross_encoder_without_library_is_a_clear_error() -> None:
    with pytest.raises(RuntimeError, match=r"sentence-transformers is not installed"):
        CrossEncoderReranker("whatever/model")
