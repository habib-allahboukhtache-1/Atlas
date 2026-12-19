"""Shared helpers for evaluation tests: the real fixture stack.

Builds the committed fixture benchmark the way production does - the
ingestion pipeline over ``benchmarks/fixture/corpus.jsonl``, then a real
rebuilt index - so runner/sweep/compare/quality tests never fake the
retrieval surface.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import sqlalchemy as sa

from atlas.evaluation.runner import canonical_sources_by_uuid
from atlas.indexing.index import Index
from atlas.indexing.rebuild import rebuild_index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.pipeline import IngestionPipeline
from atlas.ingestion.schema import metadata
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
    import uuid

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = REPO_ROOT / "benchmarks" / "fixture"
FIXTURE_DOC_COUNT = 28


class FixtureStack:
    """An open index plus its uuid -> canonical_source map."""

    def __init__(
        self,
        index: Index,
        doc_ids: dict[uuid.UUID, str],
        engine: sa.Engine,
        store: SqlDocumentStore | None = None,
        content: ContentStore | None = None,
    ) -> None:
        self.index = index
        self.doc_ids = doc_ids
        self.store = store
        self.content = content
        self.engine = engine
        self._engine = engine

    def dispose(self) -> None:
        self._engine.dispose()


def build_fixture_stack(root: Path) -> FixtureStack:
    """Ingest the fixture corpus and rebuild a real index under ``root``."""
    # StaticPool + check_same_thread=False: the API TestClient serves from
    # worker threads, and in-memory SQLite must stay one shared database
    # across them (one connection, one DB).
    engine = sa.create_engine(
        "sqlite://",
        poolclass=sa.pool.StaticPool,
        connect_args={"check_same_thread": False},
    )
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    content = ContentStore(root / "content")
    pipeline = IngestionPipeline(store, content, default_loaders())
    report = pipeline.ingest_path(FIXTURE_DIR / "corpus.jsonl")
    if not report.ok:
        raise RuntimeError(f"fixture ingestion failed: {report.summary()}")
    index_dir = root / "index"
    rebuild = rebuild_index(store, content, index_dir)
    if rebuild.num_docs != FIXTURE_DOC_COUNT:
        raise RuntimeError(f"expected {FIXTURE_DOC_COUNT} docs, indexed {rebuild.num_docs}")
    return FixtureStack(Index(index_dir), canonical_sources_by_uuid(store), engine, store, content)
