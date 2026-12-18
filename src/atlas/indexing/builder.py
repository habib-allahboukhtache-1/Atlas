"""In-memory index builder: term -> postings with positions and per-field lengths.

The builder is the single write path of the index core (Phase 3,
docs/CURRENT_PHASE.md). It consumes analyzer ``TokenStream``s and maintains:

- postings per ``(field, term)`` as ``doc -> Posting(doc, tf, positions)``,
- per-document, per-field token counts (document lengths),
- live-document bookkeeping for tombstone deletes and re-adds.

Design notes (ADR 008):

- Positions are stored **exactly as the analyzer emitted them**, gaps
  included; the builder never renumbers.
- Postings are ordered by document UUID, which is the order the segment
  writer delta-encodes against (segment-local ordinals follow the same
  UUID-sorted order).
- Deletes remove postings immediately; a later segment merge physically
  drops the freed space (chunk 6+).

This module does no scoring, ranking, or evaluation - those are Phase 4.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from atlas.indexing.fields import FIELD_TO_ID
from atlas.indexing.types import FieldStats, Posting

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping

    from atlas.analysis.tokens import TokenStream

__all__ = ["FieldStats", "IndexBuilder", "Posting"]


class IndexBuilder:
    """Mutable in-memory inverted index over analyzed token streams."""

    def __init__(self) -> None:
        # field name -> term -> doc uuid -> posting
        self._postings: dict[str, dict[str, dict[uuid.UUID, Posting]]] = {}
        # doc uuid -> field name -> token count (document lengths)
        self._lengths: dict[uuid.UUID, dict[str, int]] = {}
        # doc uuid -> {(field, term)} : reverse map so deletes are O(tokens)
        self._doc_terms: dict[uuid.UUID, set[tuple[str, str]]] = {}

    # --- writing -------------------------------------------------------------

    def add_document(self, doc_id: uuid.UUID, fields: Mapping[str, TokenStream]) -> None:
        """Index ``doc_id``'s per-field token streams, replacing any old copy.

        ``fields`` maps field names (``title``/``headings``/``body``/``url``/
        ``metadata``) to the analyzer output for that field. Positions are
        preserved verbatim, including gaps left by stop-word removal.
        """
        self._remove_document(doc_id)
        lengths: dict[str, int] = {}
        # Accumulate positions per (field, term) first so long documents do
        # not pay quadratic tuple-copying costs.
        pending: dict[tuple[str, str], list[int]] = {}
        for field, stream in fields.items():
            if field not in FIELD_TO_ID:
                raise KeyError(f"unknown field {field!r}")
            lengths[field] = len(stream)
            for token in stream:
                pending.setdefault((field, token.text), []).append(token.position)
        for (field, term), positions in pending.items():
            field_terms = self._postings.setdefault(field, {})
            doc_postings = field_terms.setdefault(term, {})
            doc_postings[doc_id] = Posting(
                doc=doc_id, tf=len(positions), positions=tuple(positions)
            )
            self._doc_terms.setdefault(doc_id, set()).add((field, term))
        self._lengths[doc_id] = lengths

    def delete(self, doc_id: uuid.UUID) -> bool:
        """Tombstone ``doc_id``: drop its postings and lengths.

        Returns ``True`` if the document existed, ``False`` otherwise.
        Segment-level tombstones and physical removal via merge come later
        (ADR 008 decision 3); in the builder the removal is immediate.
        """
        existed = doc_id in self._lengths
        self._remove_document(doc_id)
        return existed

    def _remove_document(self, doc_id: uuid.UUID) -> None:
        """Drop every trace of ``doc_id`` from postings, lengths, reverse map."""
        for field, term in self._doc_terms.pop(doc_id, ()):
            doc_postings = self._postings.get(field, {}).get(term)
            if doc_postings is not None:
                doc_postings.pop(doc_id, None)
                if not doc_postings:
                    del self._postings[field][term]
        self._lengths.pop(doc_id, None)

    # --- reading ---------------------------------------------------------------

    @property
    def num_docs(self) -> int:
        """Number of live documents (post-delete, post-replace)."""
        return len(self._lengths)

    def document_ids(self) -> list[uuid.UUID]:
        """Live document IDs, sorted by UUID (= segment ordinal order)."""
        return sorted(self._lengths)

    def terms(self, field: str) -> Iterable[str]:
        """All terms indexed for ``field`` (sorted)."""
        self._check_field(field)
        return sorted(self._postings.get(field, {}))

    def postings(self, field: str, term: str) -> list[Posting]:
        """Postings for ``term`` in ``field``, ordered by doc UUID.

        Unknown terms yield ``[]``; unknown fields raise ``KeyError``.
        """
        self._check_field(field)
        doc_postings = self._postings.get(field, {}).get(term)
        if doc_postings is None:
            return []
        return sorted(doc_postings.values(), key=lambda posting: posting.doc)

    def document_frequency(self, field: str, term: str) -> int:
        """Number of live documents with a posting for ``term`` in ``field``."""
        self._check_field(field)
        return len(self._postings.get(field, {}).get(term, {}))

    def length(self, doc_id: uuid.UUID, field: str) -> int | None:
        """Token count of ``doc_id`` in ``field``; ``None`` if absent/deleted."""
        self._check_field(field)
        return self._lengths.get(doc_id, {}).get(field)

    def field_stats(self, field: str) -> FieldStats:
        """Aggregate doc count and total token count for ``field``."""
        self._check_field(field)
        doc_count = 0
        total_tokens = 0
        for lengths in self._lengths.values():
            count = lengths.get(field, 0)
            if count > 0:
                doc_count += 1
            total_tokens += count
        return FieldStats(doc_count=doc_count, total_tokens=total_tokens)

    @staticmethod
    def _check_field(field: str) -> None:
        if field not in FIELD_TO_ID:
            raise KeyError(f"unknown field {field!r}")
