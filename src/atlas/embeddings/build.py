"""Embedding build: chunk a corpus, embed what is missing, store it.

`build_embeddings` is the resumable pipeline half (ADR 019/020):
documents are processed in the caller's deterministic order
(`SqlDocumentStore.all_documents()` orders by ID); each chunk's
point ID is deterministic per (version, doc, chunk index), so a
build interrupted halfway resumes by skipping points the store
already has (`has_point`) and embedding only the rest. Re-running
under a new model writes a new version's collection - the old
version stays queryable throughout (no downtime regeneration).

Bodies come from the content store; a document whose cleaned
content is missing/corrupt is skipped and counted - never fatal,
never fabricated.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.embeddings.chunking import chunk_document
from atlas.embeddings.store import ChunkPayload, VectorPoint, point_id_for
from atlas.ingestion.source import domain_of

if TYPE_CHECKING:
    from collections.abc import Sequence

    from atlas.config import ChunkingConfig
    from atlas.embeddings.chunking import Chunk
    from atlas.embeddings.service import Embedder, EmbeddingMetadata
    from atlas.embeddings.store import VectorStore
    from atlas.ingestion.content_store import ContentStore
    from atlas.ingestion.models import Document

__all__ = ["EmbeddingBuildReport", "build_embeddings", "payload_for"]


@dataclass(frozen=True, slots=True)
class EmbeddingBuildReport:
    """What one build did - measured, including throughput."""

    embedding_version: str
    embedding_model: str
    embedding_dim: int
    documents_seen: int
    documents_skipped_no_content: int
    chunks_total: int
    chunks_embedded: int
    chunks_skipped_existing: int
    seconds: float
    chunks_per_second: float


def payload_for(doc: Document, chunk: Chunk, meta: EmbeddingMetadata) -> ChunkPayload:
    """Vector payload for one chunk of one document (ADR 020).

    Filter fields mirror the lexical filters exactly: domain via
    the shared `domain_of`, date as a day ordinal (undated ->
    None, never matches a date filter), content kind and language
    straight from the metadata row.
    """
    return ChunkPayload(
        doc_id=chunk.doc_id,
        chunk_index=chunk.index,
        heading=chunk.heading,
        start=chunk.start,
        end=chunk.end,
        domain=domain_of(doc.canonical_source),
        published_day=doc.published_at.date().toordinal() if doc.published_at else None,
        published_at=doc.published_at.isoformat() if doc.published_at else None,
        content_kind=doc.content_kind.value,
        language=doc.language,
        embedding_model=meta.model_name,
        embedding_dim=meta.dim,
        embedding_version=meta.version,
    )


def build_embeddings(
    documents: Sequence[Document],
    content: ContentStore,
    embedder: Embedder,
    store: VectorStore,
    chunking: ChunkingConfig,
) -> EmbeddingBuildReport:
    """Embed every chunk of every document, skipping what exists."""
    started = time.perf_counter()
    meta = embedder.metadata
    total = 0
    embedded = 0
    skipped_existing = 0
    skipped_docs = 0

    for doc in documents:
        try:
            body, headings = content.load_cleaned(doc.id)
        except (FileNotFoundError, OSError, ValueError):
            skipped_docs += 1
            continue
        chunks = chunk_document(doc.id, body, headings, chunking)
        total += len(chunks)

        pending: list[Chunk] = []
        for chunk in chunks:
            pid = point_id_for(chunk.doc_id, chunk.index, meta.version)
            if store.has_point(pid, meta.version):
                skipped_existing += 1
            else:
                pending.append(chunk)
        if not pending:
            continue

        vectors = embedder.embed([chunk.embed_text for chunk in pending])
        points = [
            VectorPoint(
                point_id=point_id_for(chunk.doc_id, chunk.index, meta.version),
                vector=vector,
                payload=payload_for(doc, chunk, meta),
            )
            for chunk, vector in zip(pending, vectors, strict=True)
        ]
        store.upsert(points)
        embedded += len(points)

    seconds = time.perf_counter() - started
    return EmbeddingBuildReport(
        embedding_version=meta.version,
        embedding_model=meta.model_name,
        embedding_dim=meta.dim,
        documents_seen=len(documents),
        documents_skipped_no_content=skipped_docs,
        chunks_total=total,
        chunks_embedded=embedded,
        chunks_skipped_existing=skipped_existing,
        seconds=seconds,
        chunks_per_second=(embedded / seconds) if seconds > 0 else 0.0,
    )
