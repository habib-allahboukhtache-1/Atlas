"""Canonical-source helpers shared across layers (Phase 7 extraction).

`domain_of` decides which domain a document filters under (ADR 016):
the host of the canonical source, lowercased; scheme-only sources
(``scifact://fixture-NN`` has host ``fixture-NN``; a bare scheme has
none) fall back to the scheme; a bare path has neither and filters
under the empty domain - honest, never invented.

Lives in ingestion (source identity is an ingestion concept) so
both `atlas.api.filters` (lexical) and `atlas.embeddings` (vector
payloads) share one definition - filter equivalence between the
lexical and semantic paths (ADR 020) depends on it.
"""

from __future__ import annotations

from urllib.parse import urlparse

__all__ = ["domain_of"]


def domain_of(canonical_source: str) -> str:
    """The domain a filter matches against (ADR 016)."""
    parsed = urlparse(canonical_source)
    if parsed.hostname:
        return parsed.hostname.lower()
    return parsed.scheme.lower()
