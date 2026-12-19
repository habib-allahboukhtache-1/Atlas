"""In-process popular-query log (ADR 015).

A bounded, LRU-evicted map of query text -> times searched. Autocomplete
merges it with trie completions so frequent real queries surface next
to vocabulary terms.

Deliberately in-process only: persistence is Phase 9 analytics
territory (parking lot). The log dies with the process, and that is
the honest scope of v0.1.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["QueryLog"]


class QueryLog:
    """Bounded LRU counter over past queries."""

    def __init__(self, max_entries: int = 1_000) -> None:
        if max_entries <= 0:
            raise ValueError(f"max_entries must be positive, got {max_entries}")
        self._max_entries = max_entries
        # Insertion-ordered dict: first position = least recently seen.
        self._counts: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self._counts)

    def record(self, query: str) -> None:
        """Note one search; evicts the least-recently-used query at capacity."""
        query = query.strip()
        if not query:
            return
        count = self._counts.pop(query, 0) + 1
        # The popped query is out of the dict, so eviction can never
        # remove it; make room first, then re-insert at the newest end.
        while len(self._counts) >= self._max_entries:
            self._counts.pop(next(iter(self._counts)))
        self._counts[query] = count

    def popular(self, prefix: str = "", limit: int = 10) -> list[tuple[str, int]]:
        """Most-searched queries, optionally prefix-filtered.

        Order: count descending, then query ascending case-insensitively
        (deterministic under count ties, regardless of how the queries
        were typed). ``prefix`` matches case-insensitively.
        """
        if limit <= 0:
            return []
        needle = prefix.lower()
        items = [
            (query, count)
            for query, count in self._counts.items()
            if query.lower().startswith(needle)
        ]
        items.sort(key=lambda item: (-item[1], item[0].lower()))
        return items[:limit]

    def items(self) -> Iterator[tuple[str, int]]:
        """Iteration in insertion (LRU) order - mostly for tests."""
        yield from self._counts.items()
