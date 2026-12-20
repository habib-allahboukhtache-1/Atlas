"""Hybrid pipeline tests (Phase 7, ADR 021): real fixture stack + fakes."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import pytest

from atlas.api.filters import DocumentFilters, matches_filters
from atlas.config import ChunkingConfig
from atlas.embeddings.build import build_embeddings
from atlas.embeddings.service import HashingEmbedder
from atlas.embeddings.store import BruteForceVectorStore, MetadataFilter
from atlas.evaluation.methods import analyzed_or_query
from atlas.ranking.rerank import FakeReranker
from atlas.retrieval.engine import SearchMethod, matched_documents, search
from atlas.retrieval.fusion import reciprocal_rank_fusion, weighted_fusion
from atlas.retrieval.hybrid import hybrid_search
from atlas.retrieval.semantic import SemanticContext, semantic_search
from tests.evaluation_support import build_fixture_stack

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterator
    from pathlib import Path

    from atlas.indexing.index import Index


@pytest.fixture()
def pipeline(tmp_path: Path) -> Iterator[dict[str, object]]:
    stack = build_fixture_stack(tmp_path)
    assert stack.store is not None and stack.content is not None
    content = stack.content
    docs = stack.store.all_documents()
    embedder = HashingEmbedder(dim=64)
    store = BruteForceVectorStore()
    build_embeddings(docs, content, embedder, store, ChunkingConfig())
    context = SemanticContext(embedder=embedder, store=store)

    def document_text(doc_id: uuid.UUID) -> str:
        body, _headings = content.load_cleaned(doc_id)
        return body

    yield {
        "stack": stack,
        "index": stack.index,
        "context": context,
        "document_text": document_text,
    }
    stack.dispose()


def _assert_fsum(results: object) -> None:
    for result in results:  # type: ignore[attr-defined]
        assert result.explanation is not None
        assert result.explanation.total == pytest.approx(result.score, abs=1e-9)


def test_semantic_mode_best_chunk_and_offsets(pipeline: dict[str, object]) -> None:
    stack = pipeline["stack"]
    results = hybrid_search(
        pipeline["index"],  # type: ignore[arg-type]
        raw_query="telescope observatory",
        effective_query="telescop",
        mode="semantic",
        context=pipeline["context"],  # type: ignore[arg-type]
        k=5,
    )
    assert results
    _assert_fsum(results)
    top = results[0]
    assert top.best_chunk is not None
    assert top.semantic_score == top.score
    body, _ = stack.content.load_cleaned(top.doc)  # type: ignore[attr-defined]
    assert body[top.best_chunk.start : top.best_chunk.end]
    assert top.explanation is not None
    assert top.explanation.components[0].name == "semantic@best_chunk"


def test_hybrid_matches_manual_rrf(pipeline: dict[str, object]) -> None:
    index: Index = pipeline["index"]  # type: ignore[assignment]
    context: SemanticContext = pipeline["context"]  # type: ignore[assignment]
    effective = analyzed_or_query("telescope")
    lexical = search(index, effective, SearchMethod.BM25, k=100, explain=True)
    semantic = semantic_search(context, "telescope", top_chunks=100)
    expected = reciprocal_rank_fusion([[r.doc for r in lexical], [r.doc for r in semantic]], k=60)

    results = hybrid_search(
        index,
        raw_query="telescope",
        effective_query=effective,
        mode="hybrid",
        context=context,
        k=5,
    )
    assert [r.doc for r in results] == [doc for doc, _ in expected]
    assert [r.score for r in results] == pytest.approx([score for _, score in expected])
    _assert_fsum(results)
    for result in results:
        assert result.explanation is not None
        names = [c.name for c in result.explanation.components]
        assert names == ["rrf@lexical", "rrf@semantic"]


def test_hybrid_weighted_matches_manual(pipeline: dict[str, object]) -> None:
    index: Index = pipeline["index"]  # type: ignore[assignment]
    context: SemanticContext = pipeline["context"]  # type: ignore[assignment]
    effective = analyzed_or_query("telescope")
    lexical = search(index, effective, SearchMethod.BM25, k=100)
    semantic = semantic_search(context, "telescope", top_chunks=100)
    expected = weighted_fusion(
        [(r.doc, r.score) for r in lexical],
        [(r.doc, r.score) for r in semantic],
        lexical_weight=0.5,
        semantic_weight=0.5,
    )
    results = hybrid_search(
        index,
        raw_query="telescope",
        effective_query=effective,
        mode="hybrid_weighted",
        context=context,
        k=5,
    )
    assert [r.doc for r in results] == [doc for doc, _ in expected]
    assert [r.score for r in results] == pytest.approx([score for _, score in expected])
    _assert_fsum(results)


def test_hybrid_rerank_components_and_tail(pipeline: dict[str, object]) -> None:
    index: Index = pipeline["index"]  # type: ignore[assignment]
    context: SemanticContext = pipeline["context"]  # type: ignore[assignment]
    results = hybrid_search(
        index,
        raw_query="telescope",
        effective_query=analyzed_or_query("telescope"),
        mode="hybrid_rerank",
        context=context,
        k=5,
        reranker=FakeReranker(),
        rerank_top_n=2,
        document_text=pipeline["document_text"],  # type: ignore[arg-type]
    )
    assert len(results) >= 3
    _assert_fsum(results)
    head = results[0]
    assert head.rerank_score is not None
    assert head.explanation is not None
    names = [c.name for c in head.explanation.components]
    assert names == ["fusion@rrf", "rerank@cross_encoder"]
    delta = head.explanation.components[1]
    assert delta.value == pytest.approx(head.rerank_score - head.fusion_score)  # type: ignore[operator]
    assert "latency_ms=" in delta.detail
    tail = results[2]
    assert tail.rerank_score is None
    assert tail.explanation is not None
    assert [c.name for c in tail.explanation.components] == ["fusion@rrf"]


def test_hybrid_filters_apply_to_both_legs(pipeline: dict[str, object]) -> None:
    stack = pipeline["stack"]
    index: Index = pipeline["index"]  # type: ignore[assignment]
    context: SemanticContext = pipeline["context"]  # type: ignore[assignment]
    effective = analyzed_or_query("telescope")
    filters = DocumentFilters(domain="fixture-02")
    candidates = tuple(
        doc_id
        for doc_id in matched_documents(index, effective)
        if (doc := stack.store.get(doc_id)) is not None and matches_filters(doc, filters)  # type: ignore[attr-defined]
    )
    results = hybrid_search(
        index,
        raw_query="telescope",
        effective_query=effective,
        mode="hybrid",
        context=context,
        k=5,
        lexical_candidates=candidates,
        metadata_filter=MetadataFilter(domain="fixture-02"),
    )
    from atlas.ingestion.source import domain_of

    assert results
    for result in results:
        doc = stack.store.get(result.doc)  # type: ignore[attr-defined]
        assert doc is not None
        assert domain_of(doc.canonical_source) == "fixture-02"


def test_hybrid_is_deterministic(pipeline: dict[str, object]) -> None:
    index: Index = pipeline["index"]  # type: ignore[assignment]
    context: SemanticContext = pipeline["context"]  # type: ignore[assignment]
    kwargs = {
        "raw_query": "galaxy survey",
        "effective_query": analyzed_or_query("galaxy survey"),
        "mode": "hybrid",
        "context": context,
        "k": 5,
    }
    first = hybrid_search(index, **kwargs)  # type: ignore[arg-type]
    second = hybrid_search(index, **kwargs)  # type: ignore[arg-type]
    assert [(r.doc, r.score) for r in first] == [(r.doc, r.score) for r in second]
    assert all(math.isfinite(r.score) for r in first)


def test_hybrid_unknown_mode_and_missing_reranker(pipeline: dict[str, object]) -> None:
    index: Index = pipeline["index"]  # type: ignore[assignment]
    context: SemanticContext = pipeline["context"]  # type: ignore[assignment]
    with pytest.raises(ValueError, match="unknown hybrid mode"):
        hybrid_search(index, raw_query="x", effective_query="x", mode="nope", context=context, k=5)
    with pytest.raises(ValueError, match="reranker"):
        hybrid_search(
            index,
            raw_query="telescope",
            effective_query="telescop",
            mode="hybrid_rerank",
            context=context,
            k=5,
        )
