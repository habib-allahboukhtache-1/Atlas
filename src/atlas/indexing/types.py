"""Shared value types for the index core (Phase 3).

These are the read-side primitives Phase 4's evaluators consume; nothing
here scores or ranks (that is Phase 4, PLAN.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid


@dataclass(frozen=True, slots=True)
class Posting:
    """One (term, field, document) posting.

    ``tf`` is the term frequency in that document's field and always equals
    ``len(positions)`` (format consistency rule 2). Positions are exactly
    what the analyzer emitted, gaps included (ADR 008).
    """

    doc: uuid.UUID
    tf: int
    positions: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class FieldStats:
    """Per-field aggregates (format § 1.5 / § 7).

    ``doc_count`` counts documents with at least one token in the field;
    ``total_tokens`` is the sum of per-document token counts. Phase 4's
    BM25 derives ``avgdl = total_tokens / doc_count`` from these.
    """

    doc_count: int
    total_tokens: int

    @property
    def avg_length(self) -> float:
        """Average field length; 0.0 when no document has this field."""
        return self.total_tokens / self.doc_count if self.doc_count else 0.0
