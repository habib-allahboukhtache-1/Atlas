"""Reliability tests (Phase 8 - 'the heart of the phase', ADR 022/024).

This file holds the scenarios that need their own setup; the others
live next to what they test:

- kill a worker mid-job -> retried, no duplicates/losses:
  test_pipeline_jobs.py::test_kill_worker_mid_job_then_recover
- interrupted crawl resumes to the uninterrupted result:
  test_pipeline_jobs.py::test_interrupted_crawl_resumes_to_same_result
- repeated ingestion is idempotent:
  test_pipeline_jobs.py::test_rerun_is_idempotent +
  test_incremental_indexing.py::test_redelivery_after_commit_is_idempotent
- poison page dead-letters, crawl continues:
  test_pipeline_jobs.py::test_poison_job_dead_letters_and_crawl_continues
- robots.txt + rate-limit timing: test_crawler_fetch_crawl.py

Here: the crash window between INDEX COMMIT and JOB ACK (the ADR 024
invariant), and restarting every process at once.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from atlas.indexing.incremental import DocumentChange, IndexLedger, apply_batch
from atlas.indexing.index import Index
from atlas.jobs.backoff import BackoffPolicy
from atlas.jobs.memory import InMemoryQueue
from atlas.jobs.models import JobStatus
from tests.evaluation_support import build_fixture_stack

if TYPE_CHECKING:
    from pathlib import Path

    from tests.evaluation_support import FixtureStack


@pytest.fixture()
def deployed(tmp_path: Path) -> FixtureStack:
    return build_fixture_stack(tmp_path)


def test_kill_between_commit_and_ack(deployed: FixtureStack, tmp_path: Path) -> None:
    """ADR 024: acked only after committed; re-delivery after the crash is a no-op."""
    assert deployed.store is not None and deployed.content is not None
    index = Index(tmp_path / "crash-index")
    ledger = IndexLedger(tmp_path / "ledger.json")
    doc = deployed.store.all_documents()[0]
    change = DocumentChange(doc_id=doc.id, content_hash="hash-1")

    # The worker runs the effect (commit happens)...
    first = apply_batch(index, deployed.store, deployed.content, ledger, [change])
    assert first.committed
    version = index.manifest_version

    # ...and DIES before ack: the queue re-delivers the same job.
    second = apply_batch(index, deployed.store, deployed.content, ledger, [change])

    # The re-run is a no-op: no second commit, no duplicate document.
    assert second.unchanged == 1 and not second.committed
    assert index.manifest_version == version
    assert index.document_ids().count(doc.id) == 1


def test_restart_all_processes_recovers_queue(deployed: FixtureStack) -> None:
    """Queued AND running jobs survive a full restart (the reaper path)."""
    queue = InMemoryQueue()
    done: list[str] = []

    queued = [queue.enqueue("t", {"n": n}) for n in range(3)]
    # A job claimed by the worker that is about to be killed:
    claimed = queue.dequeue(worker_id="doomed", visibility_timeout=300)
    assert claimed is not None

    # Every process restarts: new queue object is the same store
    # (in-memory: same object), new worker, claims expired.
    from datetime import UTC, datetime, timedelta

    recovered = queue.requeue_expired(now=datetime.now(UTC) + timedelta(seconds=301))
    assert recovered == 1

    from atlas.jobs.worker import Worker, WorkerConfig

    worker = Worker(queue, {"t": lambda job: done.append(job.id)}, WorkerConfig())
    while worker.process_one() is not None:
        pass
    # 3 jobs enqueued; one was claimed by the doomed worker and recovered:
    # every job runs exactly once.
    assert len(done) == 3
    assert len(set(done)) == 3
    assert queue.stats().pending == 0
    assert all(job.status == JobStatus.SUCCEEDED for job in queue.list_jobs())
    assert {j.id for j in queued} <= set(done)


def test_failed_job_backoff_is_respected_then_retried(deployed: FixtureStack) -> None:
    """A retry never runs before its backoff window (real timestamps)."""
    queue = InMemoryQueue()
    attempts: list[int] = []

    def flaky(job: object) -> None:
        attempts.append(len(attempts) + 1)
        if len(attempts) == 1:
            raise RuntimeError("first attempt fails")

    from atlas.jobs.worker import Worker, WorkerConfig

    queue.enqueue("t", {}, max_attempts=2)
    worker = Worker(
        queue,
        {"t": flaky},
        WorkerConfig(backoff=BackoffPolicy(base_seconds=0.2, cap_seconds=0.2, jitter=0.0)),
    )
    assert worker.process_one() is not None  # fails -> FAILED with 0.2 s window
    stored = queue.list_jobs()[0]
    assert stored.status == JobStatus.FAILED
    # Immediately after: still within the window -> not claimable.
    assert queue.dequeue(worker_id="w", visibility_timeout=5) is None
    # After the window: claimable and succeeds.
    queue._jobs[stored.id] = stored.with_(available_at=stored.available_at.replace(year=2000))
    assert worker.process_one() is not None
    assert queue.list_jobs()[0].status == JobStatus.SUCCEEDED
    assert len(attempts) == 2
