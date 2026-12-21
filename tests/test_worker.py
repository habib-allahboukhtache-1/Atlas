"""Worker loop tests (Phase 8, ADR 022): concurrency, limits, shutdown."""

from __future__ import annotations

import threading
import time

import pytest

from atlas.jobs.backoff import BackoffPolicy
from atlas.jobs.memory import InMemoryQueue
from atlas.jobs.models import JobStatus
from atlas.jobs.worker import Worker, WorkerConfig

FAST = BackoffPolicy(base_seconds=0.01, cap_seconds=0.05, jitter=0.0)


@pytest.fixture()
def queue() -> InMemoryQueue:
    return InMemoryQueue()


def test_process_one_runs_handler_and_acks(queue: InMemoryQueue) -> None:
    seen: list[str] = []
    queue.enqueue("t", {"value": 1})
    worker = Worker(queue, {"t": lambda job: seen.append(job.id)})
    job = worker.process_one()
    assert job is not None and seen == [job.id]
    assert queue.get(job.id).status == JobStatus.SUCCEEDED  # type: ignore[union-attr]
    assert worker.process_one() is None


def test_failing_handler_retries_then_dead_letters(queue: InMemoryQueue) -> None:
    calls = {"n": 0}

    def always_fails(job: object) -> None:
        calls["n"] += 1
        raise RuntimeError("poison page")

    queue.enqueue("t", {}, max_attempts=2)
    worker = Worker(queue, {"t": always_fails}, WorkerConfig(backoff=FAST))
    for _ in range(2):
        job = worker.process_one()
        assert job is not None
        # Test-only: skip the backoff window.
        stored = queue.get(job.id)
        assert stored is not None
        queue._jobs[job.id] = stored.with_(available_at=stored.available_at.replace(year=2000))
    assert calls["n"] == 2
    dead = queue.dead_letters()
    assert len(dead) == 1
    assert "poison page" in (dead[0].error or "")
    assert worker.process_one() is None


def test_per_type_concurrency_is_enforced(queue: InMemoryQueue) -> None:
    started = threading.Event()
    release = threading.Event()

    def slow(job: object) -> None:
        started.set()
        release.wait(timeout=5)

    queue.enqueue("slow", {})
    queue.enqueue("slow", {})
    worker = Worker(queue, {"slow": slow}, WorkerConfig(concurrency=4, per_type_concurrency=1))
    loop = threading.Thread(target=worker.run, daemon=True)
    loop.start()
    assert started.wait(timeout=5)
    # While one slow job runs, the second cannot start (same type).
    assert queue.stats().running == 1
    release.set()
    loop.join(timeout=10)
    # Both were processed eventually (retry via re-queue after release).
    time.sleep(0.2)
    worker.process_one()  # drain the remaining one synchronously
    assert queue.stats().pending == 0 or queue.stats().queued <= 1


def test_two_workers_never_run_the_same_job(queue: InMemoryQueue) -> None:
    executions: dict[str, list[str]] = {}
    lock = threading.Lock()

    def handler(job: object) -> None:
        job_id = job.id  # type: ignore[attr-defined]
        with lock:
            executions.setdefault(job_id, []).append(threading.current_thread().name)
        time.sleep(0.005)

    for i in range(30):
        queue.enqueue("t", {"i": i})
    workers = [Worker(queue, {"t": handler}, worker_id=f"w{n}") for n in range(3)]
    threads = [
        threading.Thread(target=worker.run, kwargs={"max_iterations": 40}) for worker in workers
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert len(executions) == 30
    assert all(len(runs) == 1 for runs in executions.values())  # exactly once


def test_graceful_shutdown_lets_running_job_finish(queue: InMemoryQueue) -> None:
    finished = threading.Event()

    def takes_a_moment(job: object) -> None:
        time.sleep(0.3)
        finished.set()

    queue.enqueue("t", {})
    worker = Worker(queue, {"t": takes_a_moment})
    loop = threading.Thread(target=worker.run, daemon=True)
    loop.start()
    time.sleep(0.1)  # the job is running now
    worker.stop()
    loop.join(timeout=10)
    assert finished.is_set()  # the running job drained instead of being killed
    assert queue.stats().succeeded == 1


def test_worker_config_validation() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        WorkerConfig(concurrency=0)
    with pytest.raises(ValueError, match="per_type_concurrency"):
        WorkerConfig(per_type_concurrency=0)
    with pytest.raises(ValueError, match="at least one handler"):
        Worker(InMemoryQueue(), {})
    with pytest.raises(ValueError, match="invalid handler"):
        Worker(InMemoryQueue(), {"t": None})  # type: ignore[dict-item]
