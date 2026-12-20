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
"""

from __future__ import annotations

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
    """Build (or, when persistent, reuse) the sample stack under root."""
    if persistent:
        root.mkdir(parents=True, exist_ok=True)
        db_path = root / "sample.db"
        engine = sa.create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )
        already_built = db_path.exists()
    else:
        # StaticPool + check_same_thread=False: uvicorn serves from
        # worker threads and in-memory SQLite must stay one shared DB.
        engine = sa.create_engine(
            "sqlite://",
            poolclass=sa.pool.StaticPool,
            connect_args={"check_same_thread": False},
        )
        already_built = False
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
    app = create_app(
        settings=isolated_settings(),
        store=store,
        index=index,
        content=content,
        engine=engine,
    )
    port = int(os.environ.get("ATLAS_SAMPLE_PORT", "8000"))
    print(f"sample API serving on :{port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
