"""The crawl frontier (Phase 8, ADR 023): priority + depth + dedupe.

A heap of pending URLs keyed by ``(-priority, depth, sequence)``:
higher priority first, shallower first, FIFO within equals. Every
URL is canonicalized on push and only ever enters once (a ``seen``
set covers queued, popped and skipped URLs), which is the duplicate
detection of the whole crawl.

Single-process v1: the frontier is in memory and a crawl run is
resumable from the crawl history (already-crawled URLs are not
re-pushed), not from a serialized frontier - recorded in ADR 023.
"""

from __future__ import annotations

import heapq
import itertools
import json
import os
import tempfile
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from atlas.crawler.urls import canonicalize_url

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

__all__ = ["Frontier", "FrontierEntry"]


@dataclass(frozen=True, slots=True)
class FrontierEntry:
    """One pending URL with its crawl depth and priority."""

    url: str
    depth: int
    priority: int


@dataclass(slots=True)
class Frontier:
    """Deduplicating priority queue of URLs to crawl."""

    _heap: list[tuple[int, int, int, str]] = field(default_factory=list)
    _seq: itertools.count[int] = field(default_factory=itertools.count)
    _seen: set[str] = field(default_factory=set)

    def push(self, url: str, *, depth: int = 0, priority: int = 0) -> bool:
        """Add ``url`` (canonicalized) unless already seen; True if new."""
        canonical = canonicalize_url(url)
        if not canonical or canonical in self._seen:
            return False
        self._seen.add(canonical)
        heapq.heappush(self._heap, (-priority, depth, next(self._seq), canonical))
        return True

    def seen(self, url: str) -> bool:
        return canonicalize_url(url) in self._seen

    def pop(self) -> FrontierEntry | None:
        if not self._heap:
            return None
        neg_priority, depth, _seq, url = heapq.heappop(self._heap)
        return FrontierEntry(url=url, depth=depth, priority=-neg_priority)

    def __len__(self) -> int:
        return len(self._heap)

    @property
    def seen_count(self) -> int:
        return len(self._seen)

    # -- persistence (resumable crawls, ADR 023) ---------------------------
    def save(self, path: Path) -> None:
        """Atomically persist the pending heap and the seen set."""
        seq = next(self._seq)
        payload = {
            "heap": [list(entry) for entry in self._heap],
            "seq": seq,
            "seen": sorted(self._seen),
        }
        self._seq = itertools.count(seq)  # keep the counter going
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".frontier-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
            os.replace(tmp_name, path)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    @classmethod
    def load(cls, path: Path) -> Frontier:
        """Restore a saved frontier (empty when the file is absent)."""
        if not path.exists():
            return cls()
        payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        frontier = cls()
        frontier._heap = [tuple(entry) for entry in payload["heap"]]
        heapq.heapify(frontier._heap)
        frontier._seq = itertools.count(payload["seq"])
        frontier._seen = set(payload["seen"])
        return frontier
