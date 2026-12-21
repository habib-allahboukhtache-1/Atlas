"""Job records and their lifecycle (Phase 8, ADR 022).

One Job is one unit of work. Values are immutable: every state
change produces a new Job via :meth:`Job.with_`, so a handler can
never mutate a claimed job behind the queue's back.

Lifecycle::

    queued ──claim──> running ──ack──> succeeded
      ^                 │
      │                 └──fail (attempts < max)──> failed ──retry window──> queued
      │                                            └──fail (attempts >= max)──> dead
      └── visibility timeout expires (worker died) ── running is re-queued

``dead`` is the dead-letter queue: inspectable, manually retryable,
purgeable - never silently dropped.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

__all__ = ["Job", "JobStatus", "utcnow"]


def utcnow() -> datetime:
    """Timezone-aware UTC now (the single clock of the job system)."""
    return datetime.now(UTC)


class JobStatus(StrEnum):
    """Every state a job can be in (see the module lifecycle)."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"  # one attempt failed; waiting for the retry window
    DEAD = "dead"  # attempts exhausted -> dead-letter queue


@dataclass(frozen=True, slots=True)
class Job:
    """One unit of work with its full lifecycle state."""

    id: str
    job_type: str
    payload: dict[str, Any]
    status: JobStatus
    attempts: int
    max_attempts: int
    idempotency_key: str | None
    priority: int
    created_at: datetime
    updated_at: datetime
    available_at: datetime
    worker_id: str | None = None
    error: str | None = None

    @classmethod
    def create(
        cls,
        job_type: str,
        payload: dict[str, Any],
        *,
        max_attempts: int = 3,
        idempotency_key: str | None = None,
        priority: int = 0,
        now: datetime | None = None,
    ) -> Job:
        """A fresh queued job (id is random - attempts are what matter)."""
        if max_attempts < 1:
            raise ValueError(f"max_attempts must be >= 1, got {max_attempts}")
        moment = utcnow() if now is None else now
        return cls(
            id=str(uuid.uuid4()),
            job_type=job_type,
            payload=dict(payload),
            status=JobStatus.QUEUED,
            attempts=0,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
            priority=priority,
            created_at=moment,
            updated_at=moment,
            available_at=moment,
        )

    def with_(self, **changes: Any) -> Job:
        """A copy with ``changes`` applied and ``updated_at`` refreshed."""
        changes.setdefault("updated_at", utcnow())
        return replace(self, **changes)

    @property
    def terminal(self) -> bool:
        """True for succeeded/dead - the states a job never leaves."""
        return self.status in (JobStatus.SUCCEEDED, JobStatus.DEAD)
