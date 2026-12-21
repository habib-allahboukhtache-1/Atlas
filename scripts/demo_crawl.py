"""One-command local demo: crawl the bundled fake site, then search it.

A stranger with a checkout runs ``make demo`` and watches the whole
Phase 8 pipeline work end to end:

1. the committed fake web site (tests/fixtures/fakeweb) is served on
   an ephemeral local port - NEVER a real website;
2. a demo stack (SQLite store + content + real index under
   ``data/demo/``, git-ignored) is built;
3. the crawl -> extract -> dedupe -> embed -> index chain runs
   in-process through the real job handlers and worker;
4. a few real searches over the resulting index are printed.

Usage::

    python scripts/demo_crawl.py
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))

import sqlalchemy as sa  # noqa: E402
from tests.fakeweb import start_fake_site  # noqa: E402  (the fake site lives with the fixtures)

from atlas.config import isolated_settings  # noqa: E402
from atlas.indexing.incremental import IndexLedger  # noqa: E402
from atlas.indexing.index import Index  # noqa: E402
from atlas.ingestion.content_store import ContentStore  # noqa: E402
from atlas.ingestion.schema import metadata  # noqa: E402
from atlas.ingestion.store import SqlDocumentStore  # noqa: E402
from atlas.jobs.memory import InMemoryQueue  # noqa: E402
from atlas.jobs.registry import available_handlers, reset_registry  # noqa: E402
from atlas.jobs.worker import Worker, WorkerConfig  # noqa: E402
from atlas.pipeline.context import PipelineContext  # noqa: E402
from atlas.pipeline.stages import CRAWL, register_pipeline_handlers  # noqa: E402
from atlas.retrieval.engine import SearchMethod, search  # noqa: E402


def main() -> int:
    demo_root = REPO_ROOT / "data" / "demo"
    demo_root.mkdir(parents=True, exist_ok=True)
    engine = sa.create_engine(f"sqlite:///{(demo_root / 'demo.db').as_posix()}")
    metadata.create_all(engine)

    with start_fake_site() as site:
        settings = isolated_settings()
        settings.crawl.allowed_domains = ["127.0.0.1"]
        settings.crawl.allow_loopback = True  # the fake site is loopback
        settings.crawl.requests_per_second = 20.0
        settings.crawl.max_pages = 50

        context = PipelineContext(
            settings=settings,
            store=SqlDocumentStore(engine),
            content=ContentStore(demo_root / "content"),
            index=Index(demo_root / "index"),
            queue=InMemoryQueue(),
            ledger=IndexLedger(demo_root / "index-ledger.json"),
            dedupe_index_path=demo_root / "duplicates.json",
            crawl_state_dir=demo_root / "crawl-state",
        )
        (demo_root / "crawl-state").mkdir(exist_ok=True)
        reset_registry()
        register_pipeline_handlers(context)

        print(f"demo site: {site.base_url}/  (local fake site, never the internet)")
        context.queue.enqueue(CRAWL, {"seed_urls": [site.url("/")], "max_pages": 50})
        worker = Worker(
            context.queue,
            available_handlers(),
            WorkerConfig(concurrency=1, per_type_concurrency=1, poll_interval=0.05),
        )
        processed = 0
        while worker.process_one() is not None:
            processed += 1
        stats = context.queue.stats()
        print(
            f"pipeline: {processed} job(s) processed - "
            f"succeeded={stats.succeeded} dead={stats.dead}"
        )
        print(
            f"index: {context.index.num_docs} live doc(s), "
            f"manifest v{context.index.manifest_version}"
        )

        for query in ("telescope", "observatory galaxy", "adaptive optics"):
            results = search(context.index, query, SearchMethod.BM25, k=3)
            print(f'\nsearch "{query}" -> {len(results)} hit(s)')
            for result in results:
                doc = context.store.get(result.doc)
                title = (doc.title if doc else None) or "(untitled)"
                print(f"  {result.score:8.4f}  {title}")
    engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
