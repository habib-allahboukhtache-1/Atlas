"""Metadata filters, applied before ranking (ADR 016).

Filters derive from the existing document model - no schema change:

- **domain**: the host of ``canonical_source``; sources without a
  host fall back to the scheme. The fixture corpus sources are
  ``scifact://fixture-NN``, so each document filters under its own
  ``fixture-NN`` host - the scheme is only the domain when no host
  exists;
- **date range**: inclusive calendar days (UTC) over ``published_at``;
  documents without a date never match a date filter, in either
  direction;
- **content type**: exact match on ``content_kind`` (e.g.
  ``text/html``);
- **language**: exact match on ``language`` (e.g. ``en``).

All present filters combine with AND. The filter runs over the
candidate tuple *before* any scoring (``search(candidates=...)``), so
a filtered query is scored over exactly the visible set - filters can
never distort the ranking, and a query whose candidates are all
filtered out returns an honest ``total: 0``, never a fallback.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence
    from datetime import date

    from atlas.api.services import Services
    from atlas.ingestion.models import Document

__all__ = ["DocumentFilters", "apply_filters", "domain_of", "matches_filters"]


@dataclass(frozen=True, slots=True)
class DocumentFilters:
    """The four filter dimensions; ``None`` means "not filtering"."""

    domain: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    content_kind: str | None = None
    language: str | None = None

    @property
    def active(self) -> bool:
        """True when at least one dimension filters (the common case is False)."""
        return (
            self.domain is not None
            or self.date_from is not None
            or self.date_to is not None
            or self.content_kind is not None
            or self.language is not None
        )


def domain_of(canonical_source: str) -> str:
    """The domain a filter matches against (ADR 016).

    Host of the source, lowercased; scheme-only sources (``scifact://``)
    use the scheme; a bare path has neither, so it filters under the
    empty domain - honest, never invented.
    """
    parsed = urlparse(canonical_source)
    if parsed.hostname:
        return parsed.hostname.lower()
    return parsed.scheme.lower()


def matches_filters(doc: Document, filters: DocumentFilters) -> bool:
    """One document against the filters: every present dimension must pass."""
    if filters.domain is not None and domain_of(doc.canonical_source) != filters.domain.lower():
        return False
    if filters.content_kind is not None and doc.content_kind.value != filters.content_kind:
        return False
    if filters.language is not None and doc.language != filters.language:
        return False
    if filters.date_from is not None or filters.date_to is not None:
        if doc.published_at is None:
            # ADR 016: a document without a date never matches a date
            # filter - guessing its day would be fabrication.
            return False
        day = doc.published_at.date()
        if filters.date_from is not None and day < filters.date_from:
            return False
        if filters.date_to is not None and day > filters.date_to:
            return False
    return True


def apply_filters(
    services: Services,
    candidates: Sequence[uuid.UUID],
    filters: DocumentFilters,
) -> tuple[uuid.UUID, ...]:
    """Filter the candidate tuple by document metadata, order-preserving.

    Inactive filters return the candidates untouched (the common path
    costs nothing). A candidate whose metadata row is missing cannot
    satisfy any filter, so it is dropped - the same honesty rule the
    result cards follow.
    """
    if not filters.active:
        return tuple(candidates)
    kept: list[uuid.UUID] = []
    for doc_id in candidates:
        doc = services.store.get(doc_id)
        if doc is not None and matches_filters(doc, filters):
            kept.append(doc_id)
    return tuple(kept)
