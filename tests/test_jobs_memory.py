"""Job-system semantics (Phase 8, ADR 022) on the in-memory queue.

These are the reference tests: the Redis implementation must match
this contract (its integration test reuses the shared scenarios).
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import pytest

from atlas.jobs.backoff import BackoffPolicy
from atlas.jobs.memory import InMemoryQueue
from atlas.jobs.models import JobStatus

NO_JITTER = BackoffPolicy(base_seconds=10.0, cap_seconds=100.0, jitter=0.0)


@pytest.fixture()
def queue() -> InMemoryQueue:
    return InMemoryQueue()


def test_enqueue_dequeue_ack_lifecycle(queue: InMemoryQueue) -> None:
    job = queue.enqueue("crawl", {"url": "http://example.test/"})
    assert job.status == JobStatus.QUEUED
    assert job.attempts == 0

    claimed = queue.dequeue(worker_id="w1", visibility_timeout=30)
    assert claimed is not None
    assert claimed.id == job.id
    assert claimed.status == JobStatus.RUNNING
    assert claimed.attempts == 1
    assert claimed.worker_id == "w1"

    done = queue.ack(claimed)
    assert done.status == JobStatus.SUCCEEDED
    assert queue.dequeue(worker_id="w1", visibility_timeout=30) is None


def test_dequeue_priority_then_fifo(queue: InMemoryQueue) -> None:
    low = queue.enqueue("t", {}, priority=0)
    high = queue.enqueue("t", {}, priority=5)
    second_high = queue.enqueue("t", {}, priority=5)
    order = [
        queue.dequeue(worker_id="w", visibility_timeout=5).id  # type: ignore[union-attr]
        for _ in range(3)
    ]
    assert order == [high.id, second_high.id, low.id]


def test_dequeue_filters_job_types(queue: InMemoryQueue) -> None:
    queue.enqueue("crawl", {})
    embed = queue.enqueue("embed", {})
    claimed = queue.dequeue(worker_id="w", visibility_timeout=5, job_types=["embed"])
    assert claimed is not None and claimed.id == embed.id
    assert queue.dequeue(worker_id="w", visibility_timeout=5, job_types=["nope"]) is None


def test_visibility_timeout_requeues_for_dead_worker(queue: InMemoryQueue) -> None:
    queue.enqueue("t", {})
    claimed = queue.dequeue(worker_id="w1", visibility_timeout=30)
    assert claimed is not None
    # Another worker cannot see it while the claim is alive.
    assert queue.dequeue(worker_id="w2", visibility_timeout=30) is None
    # Time passes beyond the deadline: the reaper puts it back.
    later = datetime.now(UTC) + timedelta(seconds=31)
    assert queue.requeue_expired(now=later) == 1
    reclaimed = queue.dequeue(worker_id="w2", visibility_timeout=30)
    assert reclaimed is not None and reclaimed.id == claimed.id
    assert reclaimed.attempts == 2  # the crash attempt counted
    assert reclaimed.worker_id == "w2"


def test_extend_keeps_claim_alive(queue: InMemoryQueue) -> None:
    queue.enqueue("t", {})
    claimed = queue.dequeue(worker_id="w1", visibility_timeout=30)
    assert claimed is not None
    queue.extend(claimed, visibility_timeout=120)
    later = datetime.now(UTC) + timedelta(seconds=60)
    assert queue.requeue_expired(now=later) == 0
    with pytest.raises(ValueError, match="not claimed"):
        queue.extend(queue.enqueue("other", {}), visibility_timeout=5)


def test_retry_with_backoff_then_success(queue: InMemoryQueue) -> None:
    queue.enqueue("t", {})
    claimed = queue.dequeue(worker_id="w", visibility_timeout=5)
    assert claimed is not None
    retrying = queue.fail(claimed, "boom", backoff=NO_JITTER)
    assert retrying.status == JobStatus.FAILED
    assert retrying.error == "boom"
    # Backoff window not elapsed -> not available yet.
    assert queue.dequeue(worker_id="w", visibility_timeout=5) is None
    # Pretend the window passed by rewinding available_at.
    revived = retrying.with_(available_at=datetime.now(UTC) - timedelta(seconds=1))
    queue._jobs[revived.id] = revived  # test-only time travel
    again = queue.dequeue(worker_id="w", visibility_timeout=5)
    assert again is not None and again.attempts == 2
    assert queue.ack(again).status == JobStatus.SUCCEEDED


def test_exhausted_attempts_go_to_dead_letter_then_retry(queue: InMemoryQueue) -> None:
    job = queue.enqueue("t", {}, max_attempts=2)
    for _ in range(2):
        claimed = queue.dequeue(worker_id="w", visibility_timeout=5)
        assert claimed is not None
        last = queue.fail(claimed, "always broken", backoff=NO_JITTER)
        # Test-only time travel: skip the retry backoff window.
        queue._jobs[claimed.id] = last.with_(available_at=datetime.now(UTC) - timedelta(seconds=1))
    assert last.status == JobStatus.DEAD
    assert [j.id for j in queue.dead_letters()] == [job.id]
    assert queue.dequeue(worker_id="w", visibility_timeout=5) is None
    revived = queue.retry_dead(job.id)
    assert revived is not None and revived.status == JobStatus.QUEUED
    assert revived.attempts == 0
    assert queue.retry_dead(job.id) is None  # no longer dead


def test_idempotency_key_dedupes_live_jobs_only(queue: InMemoryQueue) -> None:
    first = queue.enqueue("t", {}, idempotency_key="page:1")
    second = queue.enqueue("t", {}, idempotency_key="page:1")
    assert second.id == first.id
    claimed = queue.dequeue(worker_id="w", visibility_timeout=5)
    assert claimed is not None
    third = queue.enqueue("t", {}, idempotency_key="page:1")  # running -> dedupe
    assert third.id == first.id
    queue.ack(claimed)
    fourth = queue.enqueue("t", {}, idempotency_key="page:1")  # terminal -> new
    assert fourth.id != first.id


def test_pause_blocks_claiming_until_resumed(queue: InMemoryQueue) -> None:
    queue.enqueue("t", {})
    queue.set_paused(True)
    assert queue.is_paused()
    assert queue.dequeue(worker_id="w", visibility_timeout=5) is None
    queue.set_paused(False)
    assert queue.dequeue(worker_id="w", visibility_timeout=5) is not None


def test_ack_and_fail_require_running(queue: InMemoryQueue) -> None:
    job = queue.enqueue("t", {})
    with pytest.raises(ValueError, match="not running"):
        queue.ack(job)
    with pytest.raises(ValueError, match="not running"):
        queue.fail(job, "x", backoff=NO_JITTER)


def test_list_purge_stats(queue: InMemoryQueue) -> None:
    a = queue.enqueue("crawl", {})
    queue.enqueue("embed", {})
    claimed = queue.dequeue(worker_id="w", visibility_timeout=5)
    assert claimed is not None
    queue.ack(claimed)
    stats = queue.stats()
    assert (stats.queued, stats.succeeded) == (1, 1)
    assert [j.id for j in queue.list_jobs(job_type="crawl")] == [a.id]
    assert len(queue.list_jobs(status=JobStatus.SUCCEEDED)) == 1
    assert queue.purge(status=JobStatus.SUCCEEDED) == 1
    assert queue.purge() == 1
    assert queue.stats().pending == 0


def test_backoff_exponential_capped_jittered() -> None:
    policy = BackoffPolicy(base_seconds=1.0, cap_seconds=8.0, jitter=0.0)
    assert [policy.delay_for_attempt(n) for n in (1, 2, 3, 4, 5)] == [1.0, 2.0, 4.0, 8.0, 8.0]

    jittered = BackoffPolicy(base_seconds=1.0, cap_seconds=8.0, jitter=0.5, seed=7)
    for attempt in (1, 2, 3):
        # Seeded policy: each call starts from the same seed, so the same
        # r is drawn - deterministic and exactly reproducible here.
        r = random.Random(7).random()
        expected = min(8.0, 2.0 ** (attempt - 1)) * (1 - 0.5 + 0.5 * 2 * r)
        assert jittered.delay_for_attempt(attempt) == pytest.approx(expected)
    # An explicit rng lets a caller stream draws instead of reseeding.
    stream = random.Random(3)
    first = jittered.delay_for_attempt(1, stream)
    second = jittered.delay_for_attempt(1, stream)
    assert first != second  # successive draws differ under jitter
    with pytest.raises(ValueError, match="attempt"):
        policy.delay_for_attempt(0)
    with pytest.raises(ValueError, match="jitter"):
        BackoffPolicy(jitter=1.5)
    with pytest.raises(ValueError, match="cap_seconds"):
        BackoffPolicy(base_seconds=5.0, cap_seconds=1.0)
