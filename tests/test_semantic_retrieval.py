"""Semantic retrieval + aggregation tests (Phase 7, ADR 021).

Uses the hashing fake embedder over tiny hand-built stores: the
fake clusters by shared vocabulary, which is exactly the
structure aggregation needs to be tested against.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest

from atlas.config import ChunkingConfig
from atlas.embeddings.build import build_embeddings, payload_for
from atlas.embeddings.chunking import chunk_document
from atlas.embeddings.service import HashingEmbedder
from atlas.embeddings.store import BruteForceVectorStore, MetadataFilter, VectorHit, point_id_for
from atlas.ingestion.source import domain_of
from atlas.retrieval.semantic import SemanticContext, aggregate_hits, semantic_search
from tests.evaluation_support import build_fixture_stack

if TYPE_CHECKING:
    from pathlib import Path

DOC_A = uuid.UUID("aaaaaaaa-0000-0000-0000-00000000000a")
DOC_B = uuid.UUID("bbbbbbbb-0000-0000-0000-00000000000b")


def _hit(doc: uuid.UUID, chunk_index: int, score: float) -> VectorHit:
    return VectorHit(
        point_id=point_id_for(doc, chunk_index, "v"),
        doc_id=doc,
        chunk_index=chunk_index,
        heading=None,
        start=0,
        end=10,
        score=score,
    )


def test_aggregate_takes_best_chunk_per_document() -> None:
    hits = [_hit(DOC_A, 0, 0.5), _hit(DOC_A, 1, 0.9), _hit(DOC_B, 0, 0.7)]
    results = aggregate_hits(hits)
    assert [r.doc for r in results] == [DOC_A, DOC_B]
    assert results[0].best.chunk_index == 1
    assert results[0].score == 0.9


def test_aggregate_tie_inside_document_prefers_earliest_chunk() -> None:
    hits = [_hit(DOC_A, 3, 0.8), _hit(DOC_A, 1, 0.8)]
    results = aggregate_hits(hits)
    assert results[0].best.chunk_index == 1


def test_aggregate_document_tie_breaks_by_uuid() -> None:
    hits = [_hit(DOC_B, 0, 0.8), _hit(DOC_A, 0, 0.8)]
    results = aggregate_hits(hits)
    assert [r.doc for r in results] == [DOC_A, DOC_B]


def test_aggregate_empty() -> None:
    assert aggregate_hits([]) == []


class _CountingHashing(HashingEmbedder):
    def __init__(self, dim: int = 64) -> None:
        super().__init__(dim=dim)
        self.queries_embedded = 0

    def embed_query(self, text: str) -> tuple[float, ...]:
        self.queries_embedded += 1
        return super().embed_query(text)


def test_semantic_search_over_fixture_corpus(tmp_path: Path) -> None:
    stack = build_fixture_stack(tmp_path)
    assert stack.store is not None and stack.content is not None
    docs = stack.store.all_documents()
    embedder = _CountingHashing(dim=64)
    store = BruteForceVectorStore()
    report = build_embeddings(docs, stack.content, embedder, store, ChunkingConfig())
    context = SemanticContext(embedder=embedder, store=store)

    results = semantic_search(context, "telescope observatory", top_chunks=50)
    assert results
    assert all(r.best.end > r.best.start for r in results)

    # The best chunk's offsets slice the real document body.
    top = results[0]
    body, _headings = stack.content.load_cleaned(top.doc)
    assert body[top.best.start : top.best.end]

    # Domain filter passes through to the store: fixture hosts only.
    filtered = semantic_search(
        context,
        "telescope",
        top_chunks=50,
        filters=MetadataFilter(domain="fixture-02"),
    )
    assert all(r.doc != top.doc or top.doc in {h.doc for h in filtered} for r in filtered)
    for result in filtered:
        doc = stack.store.get(result.doc)
        assert doc is not None
        assert domain_of(doc.canonical_source) == "fixture-02"

    # Query embedding cache: the same query twice embeds once.
    before = embedder.queries_embedded
    semantic_search(context, "telescope observatory", top_chunks=10)
    assert embedder.queries_embedded == before

    # Threshold above every cosine -> honest empty.
    assert semantic_search(context, "telescope", top_chunks=10, score_threshold=2.0) == []
    assert report.chunks_total > 0
    stack.dispose()


def test_semantic_search_rejects_nonpositive_depth(tmp_path: Path) -> None:
    context = SemanticContext(embedder=HashingEmbedder(), store=BruteForceVectorStore())
    with pytest.raises(ValueError, match="top_chunks"):
        semantic_search(context, "anything", top_chunks=0)


def test_payload_for_mirrors_lexical_domain(tmp_path: Path) -> None:
    stack = build_fixture_stack(tmp_path)
    assert stack.store is not None and stack.content is not None
    doc = stack.store.all_documents()[0]
    body, headings = stack.content.load_cleaned(doc.id)
    meta = HashingEmbedder().metadata
    chunk = chunk_document(doc.id, body, headings, ChunkingConfig())[0]
    payload = payload_for(doc, chunk, meta)
    assert payload.domain.startswith("fixture-")
    assert payload.embedding_version == meta.version
    assert payload.start == chunk.start and payload.end == chunk.end
    stack.dispose()
