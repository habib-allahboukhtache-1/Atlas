"""Cross-encoder reranking over fused results (Phase 7, ADR 019).

`Reranker` scores (query, text) pairs jointly - the expensive,
accurate step hybrid search spends only on its top N. Two
implementations: `FakeReranker` (deterministic word-overlap, for
tests - no model download) and `CrossEncoderReranker` (Sentence
Transformers cross-encoder, lazy import, the `semantic` extra).

`rerank_top_n` rescoring semantics: the top N candidates by prior
rank are rescored and reordered by rerank score (doc UUID
tie-break); candidates beyond N keep their prior order and carry
`rerank_score=None`. Latency is measured by the caller (the
pipeline times the call and reports it in the explanation).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import uuid

__all__ = [
    "CrossEncoderReranker",
    "FakeReranker",
    "RerankCandidate",
    "RerankedCandidate",
    "Reranker",
    "rerank_top_n",
]

_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True, slots=True)
class RerankCandidate:
    """One fused result eligible for reranking, with its prior rank."""

    doc: uuid.UUID
    text: str
    prior_score: float
    prior_rank: int  # 1-based rank before reranking


@dataclass(frozen=True, slots=True)
class RerankedCandidate:
    """A candidate after `rerank_top_n`; rerank_score None past the cut."""

    doc: uuid.UUID
    text: str
    prior_score: float
    prior_rank: int
    rerank_score: float | None


class Reranker(Protocol):
    """Joint (query, text) scoring; higher is more relevant."""

    @property
    def model_name(self) -> str: ...

    def score(self, query: str, texts: list[str]) -> list[float]: ...


class FakeReranker:
    """Deterministic word-overlap scorer (the test fake).

    Score = mean over distinct query terms of (1 + ln(1 + tf)),
    0 for terms absent from the text; documents containing more
    of the query's terms, more often, score higher. Crude by
    design - it exists so pipeline tests never download a model.
    """

    @property
    def model_name(self) -> str:
        return "fake-word-overlap"

    def score(self, query: str, texts: list[str]) -> list[float]:
        query_terms = set(_WORD.findall(query.lower()))
        if not query_terms:
            return [0.0] * len(texts)
        scores: list[float] = []
        for text in texts:
            counts = Counter(_WORD.findall(text.lower()))
            total = math.fsum(
                1.0 + math.log1p(counts.get(term, 0)) if counts.get(term, 0) else 0.0
                for term in query_terms
            )
            scores.append(total / len(query_terms))
        return scores


class CrossEncoderReranker:
    """Real cross-encoder via the `semantic` extra (lazy import)."""

    def __init__(
        self,
        model_name: str,
        *,
        batch_size: int = 32,
        device: str = "cpu",
    ) -> None:
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as error:
            raise RuntimeError(
                "sentence-transformers is not installed; "
                "install the semantic extra: pip install '.[semantic]'"
            ) from error
        self._model_name = model_name
        self._batch_size = batch_size
        self._model = CrossEncoder(model_name, device=device)

    @property
    def model_name(self) -> str:
        return self._model_name

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        pairs = [(query, text) for text in texts]
        scores = self._model.predict(pairs, batch_size=self._batch_size, show_progress_bar=False)
        return [float(score) for score in scores]


def rerank_top_n(
    query: str,
    candidates: list[RerankCandidate],
    reranker: Reranker,
    top_n: int,
) -> list[RerankedCandidate]:
    """Rescore the top `top_n` candidates; the rest keep prior order."""
    if top_n <= 0:
        raise ValueError(f"top_n must be positive, got {top_n}")
    ordered = sorted(candidates, key=lambda c: c.prior_rank)
    head = ordered[:top_n]
    tail = ordered[top_n:]
    if not head:
        return []
    scores = reranker.score(query, [c.text for c in head])
    reranked = [
        RerankedCandidate(
            doc=candidate.doc,
            text=candidate.text,
            prior_score=candidate.prior_score,
            prior_rank=candidate.prior_rank,
            rerank_score=score,
        )
        for candidate, score in zip(head, scores, strict=True)
    ]
    reranked.sort(key=lambda c: (-(c.rerank_score or 0.0), c.doc))
    return reranked + [
        RerankedCandidate(
            doc=candidate.doc,
            text=candidate.text,
            prior_score=candidate.prior_score,
            prior_rank=candidate.prior_rank,
            rerank_score=None,
        )
        for candidate in tail
    ]
