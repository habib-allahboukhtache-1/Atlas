"""Typed analytics events (Phase 9, ADR 025).

Three families - search, click, crawl. Job activity is deliberately
absent: the job system (Phase 8) already stores it with statuses.

Privacy is structural, not a promise: these records have no field
for an IP address, a user id, a cookie or any device fingerprint.
The only correlating value is a random per-request ``request_id``
that joins a click to the search it came from - it is generated
per request, never persisted client-side and never derived from
anything about the user.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

__all__ = [
    "ClickEvent",
    "CrawlEvent",
    "SearchEvent",
    "hash_query",
    "new_request_id",
    "utcnow",
]

_WORD = re.compile(r"[^\w\s]+", re.UNICODE)


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_request_id() -> str:
    """A random, non-reversible per-request token (never a user id)."""
    return uuid.uuid4().hex


def hash_query(text: str, salt: str) -> str:
    """Salted SHA-256 of the normalized query (non-reversible by design).

    Normalization (lowercase, punctuation collapsed, whitespace
    squeezed) groups queries that differ only in noise; the salt keeps
    hashes incomparable across deployments.
    """
    normalized = " ".join(_WORD.sub(" ", text.lower()).split())
    return hashlib.sha256(f"{salt}:{normalized}".encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class SearchEvent:
    """One search request, fully measured."""

    request_id: str
    query_hash: str
    method: str
    result_count: int
    latency_ms: float
    cache_hit: bool = False
    corrected: bool = False
    expanded: bool = False
    synthetic: bool = False
    query_text: str | None = None
    filters: dict[str, str] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=utcnow)

    def __post_init__(self) -> None:
        if not self.request_id:
            raise ValueError("search event needs a request_id")
        if len(self.query_hash) != 64:
            raise ValueError("query_hash must be a 64-char sha256 hex digest")
        if self.result_count < 0:
            raise ValueError("result_count must be >= 0")
        if self.latency_ms < 0:
            raise ValueError("latency_ms must be >= 0")


@dataclass(frozen=True, slots=True)
class ClickEvent:
    """One result click, joined to its search by request_id (opt-in)."""

    request_id: str
    doc_id: uuid.UUID
    rank: int
    synthetic: bool = False
    timestamp: datetime = field(default_factory=utcnow)

    def __post_init__(self) -> None:
        if self.rank < 1:
            raise ValueError("rank is 1-based")


@dataclass(frozen=True, slots=True)
class CrawlEvent:
    """One crawl fetch outcome (domain is public data, URL is not)."""

    domain: str
    url_hash: str
    status: int
    duration_ms: float
    bytes_fetched: int
    outcome: str  # fetched | not_modified | blocked | error
    timestamp: datetime = field(default_factory=utcnow)

    def __post_init__(self) -> None:
        if self.outcome not in ("fetched", "not_modified", "blocked", "error"):
            raise ValueError(f"unknown crawl outcome {self.outcome!r}")

    @staticmethod
    def hash_url(url: str) -> str:
        return hashlib.sha256(url.encode()).hexdigest()[:32]


def as_row(event: object) -> dict[str, Any]:
    """Dataclass -> column dict (datetime kept, filters kept as dict)."""
    from dataclasses import asdict

    row: dict[str, Any] = asdict(event)  # type: ignore[call-overload]
    if isinstance(row.get("doc_id"), uuid.UUID):
        row["doc_id"] = str(row["doc_id"])
    return row
