"""In-memory queue (Phase 8, ADR 022) - the reference semantics.

Thread-safe (`threading.Lock` around every mutation); the Redis
implementation must satisfy the same contract (pinned by shared tests
where a real Redis is available, and by this implementation's tests
always).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from atlas.jobs.models import Job, JobStatus, utcnow

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from atlas.jobs.backoff import BackoffPolicy
    from atlas.jobs.queue import QueueStats

__all__ = ["InMemoryQueue"]

# Claim deadlines live on the job itself so a reaper can find them:
# worker_id + available_at is not enough (available_at is the retry
# window), so the claim deadline is tracked in a side table.
# (Quoted: a module-level alias is evaluated at runtime.)
_Claim = tuple[str, "datetime"]  # (worker_id, deadline)


class InMemoryQueue:
    """Dict-backed queue with identical semantics to the Redis one."""

    def __init__(self) -> None:
        import threading

        self._jobs: dict[str, Job] = {}
        self._claims: dict[str, _Claim] = {}
        self._idem: dict[str, str] = {}  # idempotency key -> live job id
        self._paused = False
        self._lock = threading.Lock()

    # -- producer ---------------------------------------------------------
    def enqueue(
        self,
        job_type: str,
        payload: Mapping[str, object],
        *,
        idempotency_key: str | None = None,
        priority: int = 0,
        max_attempts: int = 3,
    ) -> Job:
        with self._lock:
            if idempotency_key is not None:
                existing_id = self._idem.get(idempotency_key)
                if existing_id is not None:
                    existing = self._jobs.get(existing_id)
                    if existing is not None and not existing.terminal:
                        return existing
            job = Job.create(
                job_type,
                dict(payload),
                max_attempts=max_attempts,
                idempotency_key=idempotency_key,
                priority=priority,
            )
            self._jobs[job.id] = job
            if idempotency_key is not None:
                self._idem[idempotency_key] = job.id
            return job

    # -- consumer ---------------------------------------------------------
    def _available(self, job: Job, now: datetime) -> bool:
        return (
            job.status in (JobStatus.QUEUED, JobStatus.FAILED)
            and job.available_at <= now
            and job.id not in self._claims
        )

    def dequeue(
        self,
        *,
        worker_id: str,
        visibility_timeout: float,
        job_types: Sequence[str] | None = None,
    ) -> Job | None:
        if visibility_timeout <= 0:
            raise ValueError(f"visibility_timeout must be positive, got {visibility_timeout}")
        from datetime import timedelta

        now = utcnow()
        with self._lock:
            if self._paused:
                return None
            candidates = [
                job
                for job in self._jobs.values()
                if self._available(job, now) and (job_types is None or job.job_type in job_types)
            ]
            if not candidates:
                return None
            best = min(candidates, key=lambda j: (-j.priority, j.created_at, j.id))
            claimed = best.with_(
                status=JobStatus.RUNNING,
                attempts=best.attempts + 1,
                worker_id=worker_id,
            )
            self._jobs[best.id] = claimed
            self._claims[best.id] = (worker_id, now + timedelta(seconds=visibility_timeout))
            return claimed

    def ack(self, job: Job) -> Job:
        with self._lock:
            current = self._require(job.id)
            if current.status != JobStatus.RUNNING:
                raise ValueError(f"job {job.id} is not running (status {current.status})")
            done = current.with_(status=JobStatus.SUCCEEDED, worker_id=None)
            self._jobs[job.id] = done
            self._claims.pop(job.id, None)
            if current.idempotency_key is not None:
                self._idem.pop(current.idempotency_key, None)
            return done

    def fail(self, job: Job, error: str, *, backoff: BackoffPolicy) -> Job:
        from datetime import timedelta

        with self._lock:
            current = self._require(job.id)
            if current.status != JobStatus.RUNNING:
                raise ValueError(f"job {job.id} is not running (status {current.status})")
            self._claims.pop(job.id, None)
            if current.attempts >= current.max_attempts:
                dead = current.with_(status=JobStatus.DEAD, worker_id=None, error=error)
                self._jobs[job.id] = dead
                if current.idempotency_key is not None:
                    self._idem.pop(current.idempotency_key, None)
                return dead
            delay = backoff.delay_for_attempt(current.attempts)
            retrying = current.with_(
                status=JobStatus.FAILED,
                worker_id=None,
                error=error,
                available_at=utcnow() + timedelta(seconds=delay),
            )
            self._jobs[job.id] = retrying
            return retrying

    def extend(self, job: Job, visibility_timeout: float) -> None:
        from datetime import timedelta

        with self._lock:
            claim = self._claims.get(job.id)
            if claim is None:
                raise ValueError(f"job {job.id} is not claimed")
            self._claims[job.id] = (claim[0], utcnow() + timedelta(seconds=visibility_timeout))

    def requeue_expired(self, *, now: datetime | None = None) -> int:
        moment = utcnow() if now is None else now
        with self._lock:
            expired = [jid for jid, (_w, deadline) in self._claims.items() if deadline <= moment]
            for job_id in expired:
                del self._claims[job_id]
                job = self._jobs[job_id]
                # Back to the queue immediately (available_at unchanged:
                # it was already due) - the crash attempt already counted.
                self._jobs[job_id] = job.with_(status=JobStatus.QUEUED, worker_id=None)
            return len(expired)

    # -- inspection -----------------------------------------------------
    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        job_type: str | None = None,
        limit: int = 100,
    ) -> list[Job]:
        with self._lock:
            jobs = [
                job
                for job in self._jobs.values()
                if (status is None or job.status == status)
                and (job_type is None or job.job_type == job_type)
            ]
        jobs.sort(key=lambda job: (job.created_at, job.id), reverse=True)
        return jobs[:limit]

    def dead_letters(self, limit: int = 100) -> list[Job]:
        return self.list_jobs(status=JobStatus.DEAD, limit=limit)

    def retry_dead(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != JobStatus.DEAD:
                return None
            revived = job.with_(
                status=JobStatus.QUEUED,
                attempts=0,
                error=None,
                worker_id=None,
                available_at=utcnow(),
            )
            self._jobs[job_id] = revived
            if revived.idempotency_key is not None:
                self._idem[revived.idempotency_key] = revived.id
            return revived

    def purge(self, *, status: JobStatus | None = None) -> int:
        with self._lock:
            doomed = [
                job_id
                for job_id, job in self._jobs.items()
                if status is None or job.status == status
            ]
            for job_id in doomed:
                job = self._jobs.pop(job_id)
                self._claims.pop(job_id, None)
                if job.idempotency_key is not None:
                    self._idem.pop(job.idempotency_key, None)
            return len(doomed)

    def stats(self) -> QueueStats:
        from atlas.jobs.queue import QueueStats

        with self._lock:
            counts = {status: 0 for status in JobStatus}
            for job in self._jobs.values():
                counts[job.status] += 1
        return QueueStats(
            queued=counts[JobStatus.QUEUED],
            running=counts[JobStatus.RUNNING],
            failed=counts[JobStatus.FAILED],
            succeeded=counts[JobStatus.SUCCEEDED],
            dead=counts[JobStatus.DEAD],
        )

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self._paused = paused

    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def close(self) -> None:
        return None

    def _require(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(f"unknown job {job_id}")
        return job
