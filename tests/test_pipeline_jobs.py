"""Pipeline-as-jobs tests (Phase 8, ADR 022-024) over the fake web site.

The whole chain - crawl -> extract -> dedupe -> embed -> index - runs
through a real Worker on an InMemoryQueue against the fixture stack
and the local fake site. No real website, no model downloads.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from atlas.config import isolated_settings
from atlas.embeddings.service import HashingEmbedder
from atlas.embeddings.store import BruteForceVectorStore
from atlas.indexing.incremental import IndexLedger
from atlas.indexing.index import Index
from atlas.jobs.backoff import BackoffPolicy
from atlas.jobs.memory import InMemoryQueue
from atlas.jobs.registry import available_handlers, reset_registry
from atlas.jobs.worker import Worker, WorkerConfig
from atlas.pipeline.context import PipelineContext
from atlas.pipeline.stages import (
    CRAWL,
    EXTRACT,
    INDEX,
    DuplicateRegistry,
    register_pipeline_handlers,
)
from atlas.retrieval.semantic import SemanticContext
from tests.evaluation_support import build_fixture_stack
from tests.fakeweb import start_fake_site

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from tests.evaluation_support import FixtureStack
    from tests.fakeweb import FakeSite


@pytest.fixture()
def pipeline(tmp_path: Path) -> Iterator[tuple[PipelineContext, FakeSite, FixtureStack]]:
    stack = build_fixture_stack(tmp_path)
    assert stack.store is not None and stack.content is not None
    with start_fake_site() as site:
        settings = isolated_settings()
        settings.crawl.allowed_domains = ["127.0.0.1"]
        settings.crawl.allow_loopback = True
        settings.crawl.requests_per_second = 1000.0
        settings.crawl.max_pages = 50
        embedder = HashingEmbedder(dim=32)
        vector_store = BruteForceVectorStore()
        context = PipelineContext(
            settings=settings,
            store=stack.store,
            content=stack.content,
            index=Index(tmp_path / "pipeline-index"),
            queue=InMemoryQueue(),
            ledger=IndexLedger(tmp_path / "ledger.json"),
            dedupe_index_path=tmp_path / "dupes.json",
            crawl_state_dir=tmp_path / "crawl-state",
            semantic=SemanticContext(embedder=embedder, store=vector_store),
            embedder=embedder,
            vector_store=vector_store,
        )
        (tmp_path / "crawl-state").mkdir(parents=True, exist_ok=True)
        reset_registry()
        register_pipeline_handlers(context)
        yield context, site, stack
        reset_registry()
    stack.dispose()


def _drain(context: PipelineContext, *, max_jobs: int = 500, passes: int = 1) -> list[str]:
    """Run a worker until the queue is empty; returns processed job types.

    ``passes`` > 1 retries after short pauses, letting retry backoffs
    elapse (the worker's default backoff is tiny in these tests).
    """
    import time

    processed: list[str] = []
    worker = Worker(
        context.queue,
        available_handlers(),
        WorkerConfig(
            concurrency=1,
            per_type_concurrency=1,
            poll_interval=0.01,
            backoff=BackoffPolicy(base_seconds=0.001, cap_seconds=0.002, jitter=0.0),
        ),
    )
    for _pass in range(passes):
        for _ in range(max_jobs):
            job = worker.process_one()
            if job is None:
                break
            processed.append(job.job_type)
        if _pass + 1 < passes:
            time.sleep(0.05)
    return processed


def _crawled_sources(history_path: Path) -> list[str]:
    from atlas.crawler.history import CrawlHistory

    history = CrawlHistory(path=history_path)
    return sorted(
        record.final_url or url
        for url, record in history.records.items()
        if record.status == 200 and record.final_url
    )


def test_full_chain_crawl_to_index(
    pipeline: tuple[PipelineContext, FakeSite, FixtureStack],
) -> None:
    context, site, _stack = pipeline
    context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/")], "max_pages": 50})
    processed = _drain(context)

    assert CRAWL in processed and EXTRACT in processed and INDEX in processed
    # The index gained documents from the crawled pages.
    assert context.index.num_docs > 0
    # robots-disallowed page was never requested.
    assert "/private/secret.html" not in site.request_paths()
    # Duplicate page content is caught by the dedupe stage.
    registry = DuplicateRegistry(path=context.dedupe_index_path)
    assert len(registry) >= 4


def test_rerun_is_idempotent(pipeline: tuple[PipelineContext, FakeSite, FixtureStack]) -> None:
    context, site, _stack = pipeline
    context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/")], "max_pages": 50})
    _drain(context)
    docs_after_first = set(context.index.document_ids())
    version_after_first = context.index.manifest_version

    # Second crawl: everything is conditional (304) or unchanged.
    context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/")], "max_pages": 50})
    _drain(context)
    assert set(context.index.document_ids()) == docs_after_first
    assert context.index.manifest_version == version_after_first  # zero new commits


def test_kill_worker_mid_job_then_recover(
    pipeline: tuple[PipelineContext, FakeSite, FixtureStack],
) -> None:
    """The job is retried after the visibility timeout; no duplicates, no loss."""
    context, site, _stack = pipeline
    context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/")], "max_pages": 50})
    worker = Worker(context.queue, available_handlers(), WorkerConfig())
    crawl_job = worker.process_one()
    assert crawl_job is not None and crawl_job.job_type == CRAWL

    # The worker claims an EXTRACT job and DIES here: claim, no run,
    # no ack (exactly what a killed process leaves behind).
    claimed = context.queue.dequeue(worker_id="dying-worker", visibility_timeout=300)
    assert claimed is not None and claimed.job_type == EXTRACT
    # Another worker cannot take THAT job while the claim is alive
    # (other pending jobs are fair game - only this one is invisible):
    other = context.queue.dequeue(worker_id="other", visibility_timeout=300)
    assert other is None or other.id != claimed.id

    # Visibility timeout expires: the job returns to the queue.
    from datetime import UTC, datetime, timedelta

    later = datetime.now(UTC) + timedelta(seconds=301)
    assert context.queue.requeue_expired(now=later) >= 1

    processed = _drain(context)
    assert EXTRACT in processed  # the job ran again
    doc_ids = context.index.document_ids()
    assert len(doc_ids) == len(set(doc_ids))  # no duplicates
    assert context.index.num_docs > 0  # nothing lost


def test_poison_job_dead_letters_and_crawl_continues(
    pipeline: tuple[PipelineContext, FakeSite, FixtureStack],
) -> None:
    context, site, _stack = pipeline
    # A malformed extract payload: unsupported kind is a skip, but a
    # corrupt base64 body raises -> retried -> dead-lettered.
    poison = context.queue.enqueue(
        EXTRACT,
        {
            "final_url": site.url("/about.html"),
            "content_type": "text/html",
            "body_b64": "!!!not-base64!!!",
            "content_hash": "x",
        },
        max_attempts=2,
    )
    context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/about.html")], "max_pages": 5})
    _drain(context, passes=3)  # let the retry backoff window elapse

    dead = context.queue.dead_letters()
    assert [job.id for job in dead] == [poison.id]
    # The rest of the work still happened:
    assert context.index.num_docs > 0


def test_interrupted_crawl_resumes_to_same_result(
    pipeline: tuple[PipelineContext, FakeSite, FixtureStack], tmp_path: Path
) -> None:
    context, site, stack = pipeline
    # Interrupted: only 2 pages of the crawl are processed.
    context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/")], "max_pages": 2})
    _drain(context)
    partial = set(context.index.document_ids())
    assert partial

    # Resume: a new crawl job continues from the persisted frontier.
    context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/")], "max_pages": 50})
    _drain(context)
    resumed = set(context.index.document_ids())

    # Uninterrupted comparison run: fresh crawl state + index over the
    # SAME document store/content (so document IDs are comparable).
    fresh_index = Index(tmp_path / "fresh-index")
    context.index = fresh_index
    context.ledger = IndexLedger(tmp_path / "fresh-ledger.json")
    context.dedupe_index_path = tmp_path / "fresh-dupes.json"
    context.crawl_state_dir = tmp_path / "fresh-crawl-state"
    context.crawl_state_dir.mkdir()
    register_pipeline_handlers(context)  # rebind closures to the new index
    context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/")], "max_pages": 50})
    _drain(context)
    uninterrupted = set(fresh_index.document_ids())

    assert resumed == uninterrupted
    assert stack.store is not None
