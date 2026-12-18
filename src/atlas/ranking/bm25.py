"""BM25 ranking (ADR 004, ADR 010 sections 2-3, docs/algorithms/bm25.md).

Per (term, field) component, with field-local df/dl/avgdl and the global
live-document count N::

    idf(t)  = ln((N - df + 0.5) / (df + 0.5) + 1)   # +1 floor: always > 0
    B(d)    = 1 - b + b * dl / avgdl
    S(t, d) = f * (k1 + 1) / (f + k1 * B(d))
    score   = sum over (term, field) of idf * S

Defaults k1 = 1.5, b = 0.75 (ADR 004), configurable per call via
:class:`BM25Config`. On a single-field corpus this reduces exactly to
docs/reference-example.md section 6 (pinned to 1e-6 by the tests).

BM25F (:mod:`atlas.ranking.bm25f`) reuses these components scaled by typed
field weights; :meth:`BM25Ranker._weight` is the scaling hook.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.ranking.scoring import (
    DocumentScore,
    PostingCache,
    ScoringTerm,
    TermContribution,
    expand_fields,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from atlas.indexing.index import Index

__all__ = ["BM25Config", "BM25Ranker", "bm25_component"]


@dataclass(frozen=True, slots=True)
class BM25Config:
    """BM25 parameters; defaults are the ADR 004 values."""

    k1: float = 1.5
    b: float = 0.75


def bm25_component(
    tf: int,
    df: int,
    dl: int,
    avgdl: float,
    n_docs: int,
    k1: float,
    b: float,
) -> float:
    """One unweighted BM25 component ``idf * S``.

    ``avgdl`` is always > 0 whenever ``df > 0`` (a field-local document
    frequency of at least one implies at least one document carries the
    field, hence a positive average length), so the norm never divides by
    zero.
    """
    idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
    norm = 1.0 - b + b * (dl / avgdl)
    return idf * tf * (k1 + 1.0) / (tf + k1 * norm)


class BM25Ranker:
    """Scores documents with BM25 (see module docstring)."""

    def __init__(self, index: Index, config: BM25Config | None = None) -> None:
        self._index = index
        self._config = BM25Config() if config is None else config

    def score(self, doc: uuid.UUID, terms: Sequence[ScoringTerm]) -> DocumentScore:
        """Score a single document; same math as :meth:`score_all`."""
        return self._score([doc], terms)[0]

    def score_all(
        self, docs: Sequence[uuid.UUID], terms: Sequence[ScoringTerm]
    ) -> list[DocumentScore]:
        """Score every document, preserving the input order."""
        return self._score(docs, terms)

    # --- implementation ---------------------------------------------------------------

    def _weight(self, field: str) -> float:
        """Field weight for one component; BM25F overrides this hook."""
        return 1.0

    def _score(
        self, docs: Sequence[uuid.UUID], terms: Sequence[ScoringTerm]
    ) -> list[DocumentScore]:
        index = self._index
        config = self._config
        n_docs = index.num_docs
        cache = PostingCache(index)
        doc_set = set(docs)
        breakdown: dict[uuid.UUID, list[TermContribution]] = {doc: [] for doc in docs}
        avgdl: dict[str, float] = {}
        seen: set[tuple[str, str]] = set()
        for term in terms:
            for field in expand_fields(term):
                key = (field, term.text)
                if key in seen:
                    continue
                seen.add(key)
                postings = cache.get(field, term.text)
                df = len(postings)
                if df == 0:
                    continue
                if field not in avgdl:
                    avgdl[field] = index.field_stats(field).avg_length
                weight = self._weight(field)
                for posting in postings:
                    if posting.doc not in doc_set:
                        continue
                    dl = index.length(posting.doc, field)
                    if dl is None:  # pragma: no cover - tf > 0 implies the field
                        continue
                    component = bm25_component(
                        posting.tf, df, dl, avgdl[field], n_docs, config.k1, config.b
                    )
                    breakdown[posting.doc].append(
                        TermContribution(
                            term=term.text,
                            field=field,
                            tf=posting.tf,
                            df=df,
                            weight=weight,
                            score=weight * component,
                        )
                    )
        return [
            DocumentScore(doc, math.fsum(c.score for c in breakdown[doc]), tuple(breakdown[doc]))
            for doc in docs
        ]
