"""The queue abstraction (Phase 8, ADR 022).

One protocol, two implementations (`InMemoryQueue` for tests and
`RedisQueue` for production), identical semantics:

- **at-least-once**: a claimed job may run again after a worker
  death or a crash between execution and ack - handlers must be
  idempotent;
- **visibility timeout**: a claim is invisible to other workers
  for a bounded time; an expired claim is re-queued by
  :meth:`Queue.requeue_expired` (the reaper);
- **backoff**: a failed attempt re-schedules the job with the
  policy's delay; attempts exhausted -> dead-letter;
- **idempotency key**: enqueueing a key that a non-terminal job
  already holds returns that job instead of creating a second one;
- **priority**: higher first among available jobs, FIFO within a
  priority (created_at, then id for determinism).

Every clock read goes through ``now`` parameters (defaulting to the
real clock) so tests can drive time deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from atlas.jobs.backoff import BackoffPolicy
    from atlas.jobs.models import Job, JobStatus

__all__ = ["Queue", "QueueStats"]


@dataclass(frozen=True, slots=True)
class QueueStats:
    """Point-in-time counts per status plus retrying/available detail."""

    queued: int
    running: int
    failed: int
    succeeded: int
    dead: int

    @property
    def pending(self) -> int:
        """Jobs that may still run: queued + running + retry-waiting."""
        return self.queued + self.running + self.failed


class Queue(Protocol):
    """The job queue contract every implementation satisfies."""

    def enqueue(
        self,
        job_type: str,
        payload: Mapping[str, object],
        *,
        idempotency_key: str | None = None,
        priority: int = 0,
        max_attempts: int = 3,
    ) -> Job:
        """Add a job (or return the existing one for a live idempotency key)."""
        ...

    def dequeue(
        self,
        *,
        worker_id: str,
        visibility_timeout: float,
        job_types: Sequence[str] | None = None,
    ) -> Job | None:
        """Atomically claim the best available job (or None)."""
        ...

    def ack(self, job: Job) -> Job:
        """Mark a running job succeeded (the ONLY terminal success path)."""
        ...

    def fail(self, job: Job, error: str, *, backoff: BackoffPolicy) -> Job:
        """Record a failed attempt: retry (with backoff) or dead-letter."""
        ...

    def extend(self, job: Job, visibility_timeout: float) -> None:
        """Heartbeat: keep the claim alive while a long job runs."""
        ...

    def requeue_expired(self, *, now: datetime | None = None) -> int:
        """Re-queue claims whose visibility timeout expired; returns count."""
        ...

    def get(self, job_id: str) -> Job | None:
        """One job by id (any status)."""
        ...

    def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        job_type: str | None = None,
        limit: int = 100,
    ) -> list[Job]:
        """Jobs filtered by status/type, newest first, bounded."""
        ...

    def dead_letters(self, limit: int = 100) -> list[Job]:
        """The dead-letter queue, newest first."""
        ...

    def retry_dead(self, job_id: str) -> Job | None:
        """Manually re-queue a dead job (attempts reset); None if not dead."""
        ...

    def purge(self, *, status: JobStatus | None = None) -> int:
        """Delete jobs (all, or one status); returns the count removed."""
        ...

    def stats(self) -> QueueStats:
        """Counts per status right now."""
        ...

    def set_paused(self, paused: bool) -> None:
        """Pause/resume claiming (workers keep running jobs, take no new ones)."""
        ...

    def is_paused(self) -> bool:
        """True while workers must not claim new jobs."""
        ...

    def close(self) -> None:
        """Release backing resources (no-op for memory)."""
        ...
