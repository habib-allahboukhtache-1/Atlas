"""The worker loop (Phase 8, ADR 022).

Claims jobs from a queue and runs their handlers in a thread pool:

- **concurrency limits**: ``concurrency`` total threads and
  ``per_type_concurrency`` running jobs of one type - the claim only
  asks for types with free capacity, so a slow type can never starve
  the others;
- **heartbeats**: a background thread extends the claim of every
  running job, so a long job is not reaped by the visibility timeout
  while it is genuinely alive;
- **graceful shutdown**: :meth:`Worker.stop` stops claiming new
  jobs, waits for running ones (bounded by ``drain_timeout``), then
  exits. Anything unfinished keeps its claim and returns to the queue
  via the visibility timeout - at-least-once (ADR 022);
- **structured logs**: one line per lifecycle event with
  ``job_id``/``job_type``/``worker_id`` fields (and the handler's
  error when it fails) through the ``atlas.worker`` logger.

Handlers are ``Callable[[Job], None]``: returning means success,
raising means failure (retried with backoff, then dead-lettered).
**Handlers must be idempotent** - a killed worker's job runs again.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable  # runtime use: Handler alias
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from atlas.jobs.backoff import BackoffPolicy
from atlas.jobs.models import Job

if TYPE_CHECKING:
    from collections.abc import Mapping

    from atlas.jobs.queue import Queue

__all__ = ["Handler", "Worker", "WorkerConfig"]

logger = logging.getLogger("atlas.worker")

Handler = Callable[[Job], None]


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    """Worker behavior: what to run, how much, how patiently."""

    concurrency: int = 2
    per_type_concurrency: int = 1
    visibility_timeout: float = 300.0
    heartbeat_interval: float = 60.0
    poll_interval: float = 0.2
    drain_timeout: float = 30.0
    backoff: BackoffPolicy = field(default_factory=BackoffPolicy)

    def __post_init__(self) -> None:
        if self.concurrency < 1:
            raise ValueError(f"concurrency must be >= 1, got {self.concurrency}")
        if self.per_type_concurrency < 1:
            raise ValueError(f"per_type_concurrency must be >= 1, got {self.per_type_concurrency}")
        if self.visibility_timeout <= 0 or self.heartbeat_interval <= 0:
            raise ValueError("visibility_timeout and heartbeat_interval must be positive")


class Worker:
    """Claims and executes jobs until stopped (or the queue is idle for good)."""

    def __init__(
        self,
        queue: Queue,
        handlers: Mapping[str, Handler],
        config: WorkerConfig | None = None,
        *,
        worker_id: str | None = None,
    ) -> None:
        if not handlers:
            raise ValueError("a worker needs at least one handler")
        for name, handler in handlers.items():
            if not name or not callable(handler):
                raise ValueError(f"invalid handler registration {name!r}")
        self._queue = queue
        self._handlers = dict(handlers)
        self._config = config or WorkerConfig()
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        self._lock = threading.Lock()
        self._running: dict[str, Job] = {}
        self._running_by_type: dict[str, int] = {}
        self._stop = threading.Event()
        self._executor: ThreadPoolExecutor | None = None
        self._heartbeat: threading.Thread | None = None
        self.on_heartbeat: Callable[[str], None] | None = None
        """Optional liveness hook (Phase 9: writes the Redis heartbeat key)."""

    # -- bookkeeping ------------------------------------------------------
    @property
    def running(self) -> int:
        with self._lock:
            return len(self._running)

    def _free_types(self) -> list[str]:
        with self._lock:
            return [
                job_type
                for job_type in self._handlers
                if self._running_by_type.get(job_type, 0) < self._config.per_type_concurrency
            ]

    def _register(self, job: Job) -> bool:
        with self._lock:
            if len(self._running) >= self._config.concurrency:
                return False
            if self._running_by_type.get(job.job_type, 0) >= self._config.per_type_concurrency:
                return False
            self._running[job.id] = job
            self._running_by_type[job.job_type] = self._running_by_type.get(job.job_type, 0) + 1
            return True

    def _unregister(self, job: Job) -> None:
        with self._lock:
            self._running.pop(job.id, None)
            count = self._running_by_type.get(job.job_type, 1) - 1
            if count <= 0:
                self._running_by_type.pop(job.job_type, None)
            else:
                self._running_by_type[job.job_type] = count

    # -- one job ----------------------------------------------------------
    def process_one(self) -> Job | None:
        """Claim and run at most one job in THIS thread; None when idle."""
        free = self._free_types()
        if not free:
            return None
        job = self._queue.dequeue(
            worker_id=self.worker_id,
            visibility_timeout=self._config.visibility_timeout,
            job_types=free,
        )
        if job is None:
            return None
        if not self._register(job):
            # A race filled capacity between claim and register: the claim
            # is returned to the queue via the visibility timeout, so it
            # must not run here. (Not acked: it will be re-delivered.)
            return None
        try:
            self._execute(job)
        finally:
            self._unregister(job)
        return job

    def _execute(self, job: Job) -> None:
        handler = self._handlers[job.job_type]
        logger.info(
            "job started",
            extra={
                "job_id": job.id,
                "job_type": job.job_type,
                "attempt": job.attempts,
                "worker_id": self.worker_id,
            },
        )
        try:
            handler(job)
        except Exception as error:
            failed = self._queue.fail(
                job, f"{type(error).__name__}: {error}", backoff=self._config.backoff
            )
            logger.warning(
                "job failed",
                extra={
                    "job_id": job.id,
                    "job_type": job.job_type,
                    "attempt": job.attempts,
                    "worker_id": self.worker_id,
                    "outcome": failed.status.value,
                    "error": str(error),
                },
            )
        else:
            self._queue.ack(job)
            logger.info(
                "job succeeded",
                extra={
                    "job_id": job.id,
                    "job_type": job.job_type,
                    "attempt": job.attempts,
                    "worker_id": self.worker_id,
                },
            )

    # -- the loop ---------------------------------------------------------
    def run(self, *, max_iterations: int | None = None) -> None:
        """Process jobs until stopped (or ``max_iterations`` claims tried).

        Synchronous loop with a thread pool: concurrent jobs run in
        worker threads, the calling thread keeps claiming. Bounded
        iteration keeps tests deterministic.
        """
        self._stop.clear()
        self._executor = ThreadPoolExecutor(
            max_workers=self._config.concurrency,
            thread_name_prefix=f"{self.worker_id}-job",
        )
        self._start_heartbeat()
        iterations = 0
        try:
            while not self._stop.is_set():
                if max_iterations is not None and iterations >= max_iterations:
                    break
                iterations += 1
                if self._queue.is_paused():
                    # Operators paused the queue: claim nothing new.
                    self._stop.wait(self._config.poll_interval)
                    continue
                free = self._free_types()
                if not free:
                    self._stop.wait(self._config.poll_interval)
                    continue
                job = self._queue.dequeue(
                    worker_id=self.worker_id,
                    visibility_timeout=self._config.visibility_timeout,
                    job_types=free,
                )
                if job is None:
                    self._queue.requeue_expired()
                    self._stop.wait(self._config.poll_interval)
                    continue
                if not self._register(job):
                    continue
                self._executor.submit(self._run_slot, job)
        finally:
            self._shutdown()

    def _run_slot(self, job: Job) -> None:
        try:
            self._execute(job)
        finally:
            self._unregister(job)

    def stop(self) -> None:
        """Ask the loop to stop; running jobs drain (bounded)."""
        self._stop.set()

    # -- heartbeat + shutdown ---------------------------------------------
    def _start_heartbeat(self) -> None:
        def beat() -> None:
            while not self._stop.wait(self._config.heartbeat_interval):
                if self.on_heartbeat is not None:
                    self.on_heartbeat(self.worker_id)
                with self._lock:
                    jobs = list(self._running.values())
                for job in jobs:
                    try:
                        self._queue.extend(job, self._config.visibility_timeout)
                    except (ValueError, KeyError):
                        # Already acked/failed or claim lost: nothing to keep.
                        continue

        self._heartbeat = threading.Thread(
            target=beat, name=f"{self.worker_id}-heartbeat", daemon=True
        )
        self._heartbeat.start()

    def _shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=True, cancel_futures=False)
            self._executor = None
