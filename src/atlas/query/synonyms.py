"""Synonym / query expansion from a small JSON file (ADR 015).

The file maps canonical terms to variant terms::

    {"automobile": ["car", "vehicle"]}

Expansion adds the variants as extra OR terms so a query for one sense
also matches the other. Every expansion is returned in the response
with its source term - the UI shows it and can remove it; nothing here
rewrites a query silently.

Design limits (deliberate, v0.1):

- one direction only (canonical -> variants); symmetric maps are just
  two entries;
- no word-net, no embeddings (Phase 7 / parking lot);
- a missing or unreadable file means *no expansion*, never an error -
  synonyms are an enhancement, not a correctness dependency.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["SynonymMap", "load_synonyms"]


class SynonymMap:
    """Canonical term -> variant terms, loaded and normalized."""

    def __init__(self, mapping: dict[str, list[str]]) -> None:
        self._mapping = {term: tuple(variants) for term, variants in mapping.items()}

    def __len__(self) -> int:
        return len(self._mapping)

    def __contains__(self, term: str) -> bool:
        return term in self._mapping

    def variants_for(self, term: str) -> list[str]:
        """Variant terms for ``term`` in file order (empty when unknown)."""
        return list(self._mapping.get(term, ()))


def load_synonyms(path: Path) -> SynonymMap:
    """Load a synonym file; missing/unreadable/malformed -> empty map.

    Malformed content is a configuration mistake, not a search failure:
    the honest behavior is to search without expansion. Entries must be
    ``{"term": ["variant", ...], ...}`` with string lists; anything else
    is skipped per-entry (one bad entry never kills the whole file).
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return SynonymMap({})
    if not isinstance(raw, dict):
        return SynonymMap({})
    mapping: dict[str, list[str]] = {}
    for term, variants in raw.items():
        if not isinstance(term, str) or not isinstance(variants, list):
            continue
        clean = [v for v in variants if isinstance(v, str) and v]
        if clean:
            mapping[term] = clean
    return SynonymMap(mapping)
