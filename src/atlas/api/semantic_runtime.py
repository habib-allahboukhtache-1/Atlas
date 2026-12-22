"""Lazy semantic runtime for the API (Phase 7, ADR 019/020).

The first semantic request builds the runtime once - chunk every
document, embed what the store lacks (resumable, ADR 020), keep
the context in `Services` - and later requests reuse it. Lexical
requests never pay the build cost. When the semantic extra or a
configured model is unavailable, or semantic retrieval is disabled
in settings, requests fail honestly with
`503 semantic_unavailable` instead of silently degrading.

Injected components (tests, sample servers) are honored verbatim:
`create_app(embedder=..., reranker=..., vector_store=...)`.
The cross-encoder reranker is built lazily on the first
`hybrid_rerank` request - semantic-only deployments never
download it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.api.errors import CODE_SEMANTIC_UNAVAILABLE, ApiError
from atlas.embeddings.build import EmbeddingBuildReport, build_embeddings
from atlas.embeddings.service import SentenceTransformersEmbedder
from atlas.embeddings.store import BruteForceVectorStore, QdrantVectorStore
from atlas.retrieval.semantic import SemanticContext

if TYPE_CHECKING:
    from atlas.api.services import Services
    from atlas.config import VectorConfig
    from atlas.embeddings.service import Embedder
    from atlas.embeddings.store import VectorStore
    from atlas.ranking.rerank import Reranker

__all__ = [
    "SemanticRuntime",
    "make_vector_store",
    "reranker_for",
    "semantic_runtime_for",
]


@dataclass(slots=True)
class SemanticRuntime:
    """Built-once semantic state: context + how it was built."""

    context: SemanticContext
    build_report: EmbeddingBuildReport
    reranker: Reranker | None = None
    _reranker_built: bool = False


def make_vector_store(config: VectorConfig) -> VectorStore:
    """Construct the configured vector store backend (ADR 020)."""
    if config.backend == "memory":
        return BruteForceVectorStore()
    if config.backend == "qdrant":
        return QdrantVectorStore(
            path=str(config.qdrant_path) if config.qdrant_path is not None else None,
            url=config.qdrant_url,
            api_key=config.qdrant_api_key,
            collection_prefix=config.collection_prefix,
        )
    raise ValueError(f"unknown vector backend {config.backend!r}; expected 'memory' or 'qdrant'")


def semantic_runtime_for(services: Services) -> SemanticRuntime:
    """The live semantic runtime, built on first semantic use."""
    if services.semantic_runtime is not None:
        return services.semantic_runtime
    if not services.settings.semantic.enabled:
        raise ApiError(
            503,
            CODE_SEMANTIC_UNAVAILABLE,
            "semantic retrieval is disabled in settings (ATLAS_SEMANTIC__ENABLED=false)",
        )
    with services.semantic_lock:
        if services.semantic_runtime is not None:
            return services.semantic_runtime
        try:
            runtime = _build_runtime(services)
        except RuntimeError as error:
            raise ApiError(503, CODE_SEMANTIC_UNAVAILABLE, str(error)) from error
        services.semantic_runtime = runtime
        return runtime


def _build_runtime(services: Services) -> SemanticRuntime:
    settings = services.settings
    embedder: Embedder = services.embedder or SentenceTransformersEmbedder(
        settings.semantic.embedding.model_name,
        batch_size=settings.semantic.embedding.batch_size,
        device=settings.semantic.embedding.device,
        normalize=settings.semantic.embedding.normalize,
        query_prefix=settings.semantic.embedding.query_prefix,
    )
    vector_store: VectorStore = services.vector_store or make_vector_store(settings.semantic.vector)
    report = build_embeddings(
        services.store.all_documents(),
        services.content,
        embedder,
        vector_store,
        settings.semantic.chunking,
    )
    return SemanticRuntime(
        context=SemanticContext(embedder=embedder, store=vector_store),
        build_report=report,
        reranker=services.reranker,
        _reranker_built=services.reranker is not None,
    )


def reranker_for(services: Services, runtime: SemanticRuntime) -> Reranker:
    """The cross-encoder, built on first `hybrid_rerank` use."""
    if runtime.reranker is not None:
        return runtime.reranker
    if runtime._reranker_built:  # a previous build attempt failed
        raise ApiError(
            503,
            CODE_SEMANTIC_UNAVAILABLE,
            "cross-encoder reranker is unavailable (see server logs)",
        )
    runtime._reranker_built = True
    from atlas.ranking.rerank import CrossEncoderReranker

    config = services.settings.semantic.rerank
    try:
        runtime.reranker = CrossEncoderReranker(
            config.model_name, batch_size=config.batch_size, device=config.device
        )
    except RuntimeError as error:
        raise ApiError(503, CODE_SEMANTIC_UNAVAILABLE, str(error)) from error
    return runtime.reranker
