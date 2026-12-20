"""The in-process search cache (ADR 016).

Correctness rule, exactly one: **the index version**. The key carries
the index manifest version, and every access checks it - when the
version changed, all entries are dropped before serving or storing
anything. Within one version the *ranking* cannot be stale: search is
deterministic, so the cache stores what the engine computed - never
rendered cards. Snippets and metadata are rebuilt from the live store
on every hit (ADR 016 amendment): body files and metadata rows can
change without a re-index, and A4's honesty rule (missing or corrupt
body -> null snippet) must hold on cache hits too.

Bounded LRU (``collections.OrderedDict``, default 256 entries from
``ApiSettings.cache_max_entries``): a full cache evicts the least
recently used entry; a ``get`` refreshes recency.

Single-process v0.1 only - multi-process consistency and Redis-scale
caching are Phase 8+ (parking lot). A hit's ``took_ms`` measures the
rebuild that actually happened, never the original miss's latency
re-served as fresh work.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Generic, TypeVar

__all__ = ["SearchCache"]

V = TypeVar("V")


class SearchCache(Generic[V]):
    """Bounded LRU of cached values, invalidated by index version."""

    def __init__(self, max_entries: int) -> None:
        if max_entries <= 0:
            raise ValueError(f"max_entries must be positive, got {max_entries}")
        self._max_entries = max_entries
        self._entries: OrderedDict[str, V] = OrderedDict()
        self._version: int | str | None = None

    @property
    def max_entries(self) -> int:
        return self._max_entries

    def get(self, key: str, version: int | str) -> V | None:
        """The cached value for ``key``, or None; stale versions clear all."""
        self._invalidate_if_stale(version)
        value = self._entries.get(key)
        if value is None:
            return None
        self._entries.move_to_end(key)
        return value

    def put(self, key: str, version: int | str, value: V) -> None:
        """Store ``value`` under ``key``, evicting the LRU entry if full."""
        self._invalidate_if_stale(version)
        self._entries[key] = value
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def _invalidate_if_stale(self, version: int | str) -> None:
        if self._version is not None and version != self._version:
            self._entries.clear()
        self._version = version

    def __len__(self) -> int:
        return len(self._entries)
