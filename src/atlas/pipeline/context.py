"""Everything the pipeline job handlers need, built once per worker.

`PipelineContext.from_settings` wires the real stack (PostgreSQL store,
on-disk content + index, Redis queue); tests construct it directly with
throwaway SQLite/temp-dir/InMemoryQueue components and fakes - the same
dependency-injection shape the API uses (ADR 014).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from atlas.indexing.incremental import IndexLedger

if TYPE_CHECKING:
    from pathlib import Path

    from atlas.config import AtlasSettings
    from atlas.embeddings.service import Embedder
    from atlas.embeddings.store import VectorStore
    from atlas.indexing.index import Index
    from atlas.ingestion.content_store import ContentStore
    from atlas.ingestion.store import SqlDocumentStore
    from atlas.jobs.queue import Queue
    from atlas.ranking.rerank import Reranker
    from atlas.retrieval.semantic import SemanticContext

__all__ = ["PipelineContext"]


@dataclass(slots=True)
class PipelineContext:
    """The services and state every pipeline handler shares."""

    settings: AtlasSettings
    store: SqlDocumentStore
    content: ContentStore
    index: Index
    queue: Queue
    ledger: IndexLedger = field(default_factory=IndexLedger)
    dedupe_index_path: Path | None = None
    crawl_state_dir: Path | None = None
    """History + frontier + duplicate registry live here when set."""
    semantic: SemanticContext | None = None
    reranker: Reranker | None = None
    embedder: Embedder | None = None
    vector_store: VectorStore | None = None
