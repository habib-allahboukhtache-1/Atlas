"""Shared value types for Phase 4 ranking (ADR 010, ADR 011).

Scoring consumes *analyzed* query terms: the parser produces raw text, the
caller (Phase 4's ``search`` interface) analyzes it with the same analyzer
as indexing and hands the rankers :class:`ScoringTerm` pairs. Duplicate
(field, text) pairs are one query term for summed methods (TF-IDF, BM25,
BM25F); the cosine option counts query-side occurrences instead (ADR 010
section 1: ``f(t,q)`` = occurrences of ``t`` in the query).

Every :class:`DocumentScore` carries its per-(term, field)
:class:`TermContribution` breakdown, and ``score`` is the ``math.fsum`` of
those contributions - the explain-mode invariant from ADR 011 holds from
the first method onward.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.indexing.fields import FIELD_TO_ID

if TYPE_CHECKING:
    import uuid

    from atlas.indexing.index import Index
    from atlas.indexing.types import Posting

__all__ = [
    "DocumentScore",
    "PostingCache",
    "ScoringTerm",
    "TermContribution",
    "expand_fields",
]


@dataclass(frozen=True, slots=True)
class ScoringTerm:
    """One analyzed query term occurrence for scoring.

    ``field`` is ``None`` for unqualified terms (every field); otherwise
    the term only scores in that field. ``text`` is the analyzed token
    (stop-word-only query terms analyze to nothing and never appear here).
    """

    field: str | None
    text: str


@dataclass(frozen=True, slots=True)
class TermContribution:
    """One query term's weighted contribution to a document's score.

    ``tf``/``df`` are the document-side values in ``field`` (raw term
    frequency and field-local document frequency); ``weight`` is the field
    weight applied (1.0 for unweighted methods, :class:`FieldWeights`
    values for BM25F); ``score`` is ``weight`` times the raw component.
    """

    term: str
    field: str
    tf: int
    df: int
    weight: float
    score: float


@dataclass(frozen=True, slots=True)
class DocumentScore:
    """A document's score plus its exact contribution breakdown.

    ``score`` is ``math.fsum`` over ``contributions`` scores, so a
    breakdown always sums to the final score (ADR 011 explain contract).
    """

    doc: uuid.UUID
    score: float
    contributions: tuple[TermContribution, ...]


def expand_fields(term: ScoringTerm) -> tuple[str, ...]:
    """Fields a scoring term applies to: its own field, or all of them."""
    if term.field is not None:
        return (term.field,)
    return tuple(FIELD_TO_ID)


class PostingCache:
    """Per-query cache of ``(field, term) -> shadow-filtered postings``.

    Rankers score many documents against the same terms; each
    :meth:`Index.postings` read is served once per query.
    """

    def __init__(self, index: Index) -> None:
        self._index = index
        self._cache: dict[tuple[str, str], list[Posting]] = {}

    def get(self, field: str, term: str) -> list[Posting]:
        """Postings for ``(field, term)``, fetched at most once."""
        key = (field, term)
        postings = self._cache.get(key)
        if postings is None:
            postings = self._index.postings(field, term)
            self._cache[key] = postings
        return postings
