"""Redis queue integration (Phase 8, ADR 022) against a REAL Redis.

Skipped unless ATLAS_REDIS_URL is set (CI runs it with a service;
locally: `docker run -d -p 6379:6379 redis:7-alpine` then

    $env:ATLAS_REDIS_URL="redis://localhost:6379/15"; pytest tests/test_jobs_redis_integration.py

The same scenarios as the in-memory reference tests, pinned on the
Redis implementation - one contract, two backends.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from atlas.jobs.backoff import BackoffPolicy
from atlas.jobs.models import JobStatus
from atlas.jobs.redis_queue import RedisQueue

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.skipif(
    os.environ.get("ATLAS_REDIS_URL") is None,
    reason="ATLAS_REDIS_URL not set (needs a real Redis)",
)

NO_JITTER = BackoffPolicy(base_seconds=10.0, cap_seconds=100.0, jitter=0.0)


@pytest.fixture()
def queue() -> Iterator[RedisQueue]:
    pytest.importorskip("redis")
    import redis

    client = redis.Redis.from_url(
        os.environ["ATLAS_REDIS_URL"], decode_responses=True
    )
    unique = f"test:{uuid.uuid4().hex}"
    built = RedisQueue(client, prefix=unique)
    yield built
    # Isolate every test: drop this run's keys.
    for key in client.scan_iter(match=f"{unique}:*"):
        client.delete(key)
    client.close()


def test_lifecycle_and_stats(queue: RedisQueue) -> None:
    job = queue.enqueue("crawl", {"url": "http://example.test/"})
    claimed = queue.dequeue(worker_id="w1", visibility_timeout=30)
    assert claimed is not None and claimed.id == job.id
    assert claimed.attempts == 1
    done = queue.ack(claimed)
    assert done.status == JobStatus.SUCCEEDED
    assert queue.stats().succeeded == 1
    assert queue.dequeue(worker_id="w1", visibility_timeout=30) is None


def test_idempotency_and_type_filter(queue: RedisQueue) -> None:
    first = queue.enqueue("t", {}, idempotency_key="page:1")
    assert queue.enqueue("t", {}, idempotency_key="page:1").id == first.id
    embed = queue.enqueue("embed", {})
    claimed = queue.dequeue(worker_id="w", visibility_timeout=5, job_types=["embed"])
    assert claimed is not None and claimed.id == embed.id
    # The other job is untouched (attempts not inflated by the scan).
    assert queue.get(first.id).attempts == 0  # type: ignore[union-attr]


def test_visibility_reaper(queue: RedisQueue) -> None:
    queue.enqueue("t", {})
    claimed = queue.dequeue(worker_id="w1", visibility_timeout=30)
    assert claimed is not None
    assert queue.dequeue(worker_id="w2", visibility_timeout=30) is None
    later = datetime.now(UTC) + timedelta(seconds=31)
    assert queue.requeue_expired(now=later) == 1
    reclaimed = queue.dequeue(worker_id="w2", visibility_timeout=30)
    assert reclaimed is not None and reclaimed.attempts == 2


def test_retry_then_dead_letter_then_manual_retry(queue: RedisQueue) -> None:
    job = queue.enqueue("t", {}, max_attempts=2)
    for _ in range(2):
        claimed = queue.dequeue(worker_id="w", visibility_timeout=5)
        assert claimed is not None
        last = queue.fail(claimed, "broken", backoff=NO_JITTER)
        # Skip the backoff window.
        queue._redis.zadd(queue._key("delayed"), {claimed.id: 0})
    assert last.status == JobStatus.DEAD
    dead = queue.dead_letters()
    assert [j.id for j in dead] == [job.id]
    revived = queue.retry_dead(job.id)
    assert revived is not None and revived.status == JobStatus.QUEUED
    assert revived.attempts == 0


def test_two_workers_never_claim_the_same_job(queue: RedisQueue) -> None:
    for i in range(20):
        queue.enqueue("t", {"i": i})
    claimed: list[str] = []
    lock = threading.Lock()

    def worker(name: str) -> None:
        while True:
            job = queue.dequeue(worker_id=name, visibility_timeout=30)
            if job is None:
                return
            with lock:
                claimed.append(job.id)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(claimed) == 20
    assert len(set(claimed)) == 20  # no double claim


def test_extend_and_unknown_job_errors(queue: RedisQueue) -> None:
    queue.enqueue("t", {})
    claimed = queue.dequeue(worker_id="w", visibility_timeout=30)
    assert claimed is not None
    queue.extend(claimed, visibility_timeout=120)
    later = datetime.now(UTC) + timedelta(seconds=60)
    assert queue.requeue_expired(now=later) == 0
    queue.ack(claimed)
    # A second ack reads the stored (now succeeded) job and refuses.
    with pytest.raises(ValueError, match="not running"):
        queue.ack(claimed)
    time.sleep(0)  # keep the sleeps import honest if extended later
