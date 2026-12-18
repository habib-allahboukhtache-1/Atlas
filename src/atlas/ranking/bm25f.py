"""BM25F-style field-weighted BM25 (ADR 010 section 3, docs/algorithms/bm25.md).

``bm25f = sum over (term, field) of W_f * idf * S`` - the exact per-field
components of :mod:`atlas.ranking.bm25` scaled by typed field weights
(:class:`FieldWeights`, defaults title 2.0, headings 1.5, body 1.0, url
0.5, metadata 0.5; design choices, documented as such in ADR 010).

Properties (pinned by tests, ADR 010 correction note): uniform weights
(``W_f = 1`` for every field) reproduce plain BM25 exactly; ``W_body = 1``
with every other weight 0 reproduces plain BM25 on body-qualified query
terms. Full Robertson-Zaragoza BM25F (its own per-field normalization and
document-level pivot) is parked.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from atlas.ranking.bm25 import BM25Config, BM25Ranker

if TYPE_CHECKING:
    from atlas.indexing.index import Index

__all__ = ["BM25FConfig", "BM25FRanker", "FieldWeights"]


@dataclass(frozen=True, slots=True)
class FieldWeights:
    """Typed per-field BM25F weights (ADR 010 section 3 defaults)."""

    title: float = 2.0
    headings: float = 1.5
    body: float = 1.0
    url: float = 0.5
    metadata: float = 0.5

    def weight_of(self, field: str) -> float:
        """Weight for one field; unknown fields raise ``KeyError``."""
        match field:
            case "title":
                return self.title
            case "headings":
                return self.headings
            case "body":
                return self.body
            case "url":
                return self.url
            case "metadata":
                return self.metadata
            case _:
                raise KeyError(f"unknown field {field!r}")


@dataclass(frozen=True, slots=True)
class BM25FConfig:
    """BM25F parameters: BM25 k1/b plus the typed field weights."""

    k1: float = 1.5
    b: float = 0.75
    weights: FieldWeights = field(default_factory=FieldWeights)


class BM25FRanker(BM25Ranker):
    """BM25 with per-field component weights (see module docstring)."""

    def __init__(self, index: Index, config: BM25FConfig | None = None) -> None:
        resolved = BM25FConfig() if config is None else config
        super().__init__(index, BM25Config(k1=resolved.k1, b=resolved.b))
        self._weights = resolved.weights

    def _weight(self, field: str) -> float:
        return self._weights.weight_of(field)
