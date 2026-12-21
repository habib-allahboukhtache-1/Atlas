"""Per-URL crawl history (Phase 8, ADR 023/024).

The incremental-recrawl state: for every canonical URL, the last
outcome (status, final URL, ETag, Last-Modified, content hash), the
consecutive failure count (tombstoning after N), and timestamps.
Backed by a JSON file with atomic writes when a path is given,
purely in memory otherwise (tests).
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["CrawlHistory", "UrlRecord"]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(slots=True)
class UrlRecord:
    """Everything remembered about one URL across crawls."""

    url: str
    status: int | None = None
    final_url: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    content_hash: str | None = None
    failures: int = 0
    blocked_by_robots: bool = False
    tombstoned: bool = False
    last_crawled_at: str | None = None
    last_error: str | None = None


@dataclass(slots=True)
class CrawlHistory:
    """The per-URL records, optionally persisted to one JSON file."""

    path: Path | None = None
    records: dict[str, UrlRecord] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.path is not None and self.path.exists():
            raw: dict[str, dict[str, Any]] = json.loads(self.path.read_text(encoding="utf-8"))
            self.records = {url: UrlRecord(**{**record, "url": url}) for url, record in raw.items()}

    def get(self, url: str) -> UrlRecord | None:
        return self.records.get(url)

    def record_success(
        self,
        url: str,
        *,
        status: int,
        final_url: str,
        etag: str | None,
        last_modified: str | None,
        content_hash: str | None,
    ) -> UrlRecord:
        """A fetched page: failures reset, tombstone lifted."""
        record = self.records.setdefault(url, UrlRecord(url=url))
        record.status = status
        record.final_url = final_url
        record.etag = etag
        record.last_modified = last_modified
        record.content_hash = content_hash
        record.failures = 0
        record.blocked_by_robots = False
        record.tombstoned = False
        record.last_error = None
        record.last_crawled_at = _now()
        self.save()
        return record

    def record_not_modified(self, url: str) -> UrlRecord:
        """304: content unchanged, failures reset."""
        record = self.records.setdefault(url, UrlRecord(url=url))
        record.status = 304
        record.failures = 0
        record.last_crawled_at = _now()
        self.save()
        return record

    def record_failure(self, url: str, error: str, *, tombstone_after: int) -> UrlRecord:
        """A failed fetch: count it; tombstone at the threshold."""
        record = self.records.setdefault(url, UrlRecord(url=url))
        record.failures += 1
        record.last_error = error
        record.last_crawled_at = _now()
        if record.failures >= tombstone_after:
            record.tombstoned = True
        self.save()
        return record

    def record_robots_blocked(self, url: str) -> UrlRecord:
        record = self.records.setdefault(url, UrlRecord(url=url))
        record.blocked_by_robots = True
        record.last_crawled_at = _now()
        self.save()
        return record

    def tombstoned_urls(self) -> list[str]:
        return sorted(url for url, record in self.records.items() if record.tombstoned)

    def save(self) -> None:
        """Atomic write (temp file + replace), no-op for in-memory history."""
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {url: asdict(record) for url, record in sorted(self.records.items())}
        fd, tmp_name = tempfile.mkstemp(dir=self.path.parent, prefix=".history-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=1, sort_keys=True)
            os.replace(tmp_name, self.path)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
