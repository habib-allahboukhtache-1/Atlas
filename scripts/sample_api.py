"""Serve the ATLAS API over the committed fixture corpus (dev/demo).

Builds the real stack the way production does - SQLite metadata
store, ingestion pipeline over ``benchmarks/fixture/corpus.jsonl``,
a real rebuilt index in a temp directory - then serves
``create_app()`` with everything injected. No Postgres, no
environment dependence: one command gives a backend with real data
behind every endpoint, for `make dev` and the Playwright suite.

Run:  python scripts/sample_api.py            (port 8000, override
      with ATLAS_SAMPLE_PORT)

Pass --sample-dir PATH (or set ATLAS_SAMPLE_DIR) to build/reuse a
persistent stack there instead of a temp directory; add
--build-only to build it (the `make sample-data` command) and exit
without serving.

Semantic modes (Phase 7) are wired when the `semantic` extra is
installed: the real open-source embedder/reranker (models cached by
Hugging Face after first use) over a local Qdrant under the sample
root. Without the extra the API still serves; semantic requests
answer 503 semantic_unavailable, honestly.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))

import sqlalchemy as sa  # noqa: E402
import uvicorn  # noqa: E402

from atlas.api.app import create_app  # noqa: E402
from atlas.config import isolated_settings  # noqa: E402
from atlas.indexing.index import Index  # noqa: E402
from atlas.indexing.rebuild import rebuild_index  # noqa: E402
from atlas.ingestion.content_store import ContentStore  # noqa: E402
from atlas.ingestion.loaders import default_loaders  # noqa: E402
from atlas.ingestion.pipeline import IngestionPipeline  # noqa: E402
from atlas.ingestion.schema import metadata  # noqa: E402
from atlas.ingestion.store import SqlDocumentStore  # noqa: E402


def build_stack(
    root: Path, persistent: bool
) -> tuple[SqlDocumentStore, Index, ContentStore, sa.Engine, int]:
    """Build (or, when persistent, reuse) the sample stack under root.

    The metadata store is always a FILE-backed SQLite: uvicorn serves
    requests from several threads, and a single shared in-memory
    connection breaks the moment two searches run concurrently (the
    Compare view does exactly that - it was a real HTTP 500,
    InterfaceError). A file DB gives SQLAlchemy a normal connection
    pool, one connection per thread, like production Postgres.
    """
    root.mkdir(parents=True, exist_ok=True)
    db_path = root / "sample.db"
    engine = sa.create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    already_built = persistent and db_path.exists()
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    content = ContentStore(root / "content")
    index_dir = root / "index"
    if already_built:
        num_docs = Index(index_dir).get_stats().num_docs
        return store, Index(index_dir), content, engine, num_docs
    pipeline = IngestionPipeline(store, content, default_loaders())
    report = pipeline.ingest_path(REPO_ROOT / "benchmarks" / "fixture" / "corpus.jsonl")
    if not report.ok:
        raise SystemExit(f"fixture ingestion failed: {report.summary()}")
    rebuild = rebuild_index(store, content, index_dir)
    return store, Index(index_dir), content, engine, rebuild.num_docs


def main() -> None:
    argv = sys.argv[1:]
    build_only = "--build-only" in argv
    sample_dir = os.environ.get("ATLAS_SAMPLE_DIR")
    if "--sample-dir" in argv:
        sample_dir = argv[argv.index("--sample-dir") + 1]
    persistent = sample_dir is not None
    root = (
        Path(sample_dir)
        if sample_dir is not None
        else Path(tempfile.mkdtemp(prefix="atlas-sample-"))
    )
    store, index, content, engine, num_docs = build_stack(root, persistent)
    print(f"sample data ready: {num_docs} docs (root: {root})", flush=True)
    if build_only:
        return
    embedder = reranker = vector_store = None
    if importlib.util.find_spec("sentence_transformers") is not None:
        from atlas.embeddings.service import SentenceTransformersEmbedder
        from atlas.embeddings.store import QdrantVectorStore
        from atlas.ranking.rerank import CrossEncoderReranker

        settings = isolated_settings()
        embedder = SentenceTransformersEmbedder(
            settings.semantic.embedding.model_name,
            batch_size=settings.semantic.embedding.batch_size,
            device=settings.semantic.embedding.device,
        )
        reranker = CrossEncoderReranker(settings.semantic.rerank.model_name)
        vector_store = QdrantVectorStore(path=str(root / "qdrant"))
        print("semantic modes: enabled (local open-source models)", flush=True)
    else:
        print("semantic modes: unavailable (install the semantic extra)", flush=True)
    settings = isolated_settings()
    # The admin tokens are SECRETS: environment only, never defaults.
    settings.api.admin_token = os.environ.get("ATLAS_API__ADMIN_TOKEN")
    settings.api.admin_read_token = os.environ.get("ATLAS_API__ADMIN_READ_TOKEN")
    # Analytics: events land in the same SQLite file, so the control
    # room (`make load` + admin API) has real data to show.
    from atlas.analytics.schema import metadata as analytics_metadata
    from atlas.analytics.store import EventStore

    analytics_metadata.create_all(engine)
    event_store = EventStore(engine)
    admin_configured = (
        settings.api.admin_token is not None or settings.api.admin_read_token is not None
    )
    print(
        "admin API: "
        + (
            "enabled (tokens from the environment)"
            if admin_configured
            else "closed - set ATLAS_API__ADMIN_TOKEN / ATLAS_API__ADMIN_READ_TOKEN to open it"
        ),
        flush=True,
    )

    # Jobs: one in-process queue shared by the API (admin actions) and
    # an optional in-process worker, so Search Lab runs really execute.
    from atlas.indexing.incremental import IndexLedger
    from atlas.jobs.memory import InMemoryQueue
    from atlas.jobs.registry import available_handlers, reset_registry
    from atlas.jobs.worker import Worker, WorkerConfig
    from atlas.pipeline.context import PipelineContext
    from atlas.pipeline.stages import register_pipeline_handlers
    from atlas.retrieval.semantic import SemanticContext

    queue = InMemoryQueue()
    state_dir = root / "crawl-state"
    state_dir.mkdir(parents=True, exist_ok=True)
    context = PipelineContext(
        settings=settings,
        store=store,
        content=content,
        index=index,
        queue=queue,
        ledger=IndexLedger(state_dir / "index-ledger.json"),
        dedupe_index_path=state_dir / "duplicates.json",
        crawl_state_dir=state_dir,
        semantic=(
            SemanticContext(embedder=embedder, store=vector_store)
            if embedder is not None and vector_store is not None
            else None
        ),
        reranker=reranker,
        embedder=embedder,
        vector_store=vector_store,
    )
    reset_registry()
    register_pipeline_handlers(context)

    app = create_app(
        settings=settings,
        store=store,
        index=index,
        content=content,
        engine=engine,
        embedder=embedder,
        reranker=reranker,
        vector_store=vector_store,
        event_store=event_store,
        queue=queue,
    )
    if os.environ.get("ATLAS_SAMPLE_WORKER") == "1":
        import threading

        worker = Worker(
            queue,
            available_handlers(),
            WorkerConfig(concurrency=1, per_type_concurrency=1, poll_interval=0.1),
        )
        threading.Thread(target=worker.run, name="sample-worker", daemon=True).start()
        print("in-process worker: running", flush=True)

    port = int(os.environ.get("ATLAS_SAMPLE_PORT", "8000"))
    print(f"sample API serving on :{port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
