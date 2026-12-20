"""Phase 7 methods in the Phase 5 registry (ADR 021): same seam, no changes."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from atlas.config import ChunkingConfig
from atlas.embeddings.build import build_embeddings
from atlas.embeddings.service import HashingEmbedder
from atlas.embeddings.store import BruteForceVectorStore
from atlas.evaluation.methods import MethodRequest, get_method, method_names
from atlas.ranking.config import RankingConfig
from atlas.ranking.rerank import FakeReranker
from atlas.retrieval.semantic import SemanticContext
from tests.evaluation_support import build_fixture_stack

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterator
    from pathlib import Path

    from atlas.embeddings.store import VectorStore


@pytest.fixture()
def semantic_request(tmp_path: Path) -> Iterator[MethodRequest]:
    stack = build_fixture_stack(tmp_path)
    assert stack.store is not None and stack.content is not None
    content = stack.content
    embedder = HashingEmbedder(dim=64)
    store: VectorStore = BruteForceVectorStore()
    build_embeddings(stack.store.all_documents(), content, embedder, store, ChunkingConfig())

    def document_text(doc_id: uuid.UUID) -> str:
        body, _headings = content.load_cleaned(doc_id)
        return body

    request = MethodRequest(
        index=stack.index,
        query="telescope observatory survey",
        k=10,
        config=RankingConfig(),
        semantic=SemanticContext(embedder=embedder, store=store),
        reranker=FakeReranker(),
        document_text=document_text,
    )
    yield request
    stack.dispose()


def test_semantic_methods_are_registered_alongside_lexical() -> None:
    names = set(method_names())
    assert {"boolean", "tfidf", "bm25", "bm25f"} <= names
    assert {"semantic", "hybrid", "hybrid_rerank", "hybrid_weighted"} <= names


@pytest.mark.parametrize("method", ["semantic", "hybrid", "hybrid_rerank", "hybrid_weighted"])
def test_semantic_methods_rank_real_documents(semantic_request: MethodRequest, method: str) -> None:
    results = get_method(method)(semantic_request)
    assert results
    assert len({r.doc for r in results}) == len(results)
    assert all(isinstance(r.score, float) for r in results)


def test_semantic_method_without_context_fails_clearly(tmp_path: Path) -> None:
    stack = build_fixture_stack(tmp_path)
    request = MethodRequest(index=stack.index, query="telescope", k=5, config=RankingConfig())
    with pytest.raises(ValueError, match="semantic context"):
        get_method("semantic")(request)
    stack.dispose()


def test_hybrid_rerank_without_reranker_fails_clearly(
    semantic_request: MethodRequest,
) -> None:
    request = MethodRequest(
        index=semantic_request.index,
        query="telescope",
        k=5,
        config=RankingConfig(),
        semantic=semantic_request.semantic,
        document_text=semantic_request.document_text,
    )
    with pytest.raises(ValueError, match="reranker"):
        get_method("hybrid_rerank")(request)
