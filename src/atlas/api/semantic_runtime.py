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
    from atlas.config import SemanticSettings, VectorConfig
    from atlas.embeddings.service import Embedder
    from atlas.embeddings.store import VectorStore
    from atlas.ranking.rerank import Reranker

__all__ = [
    "SemanticRuntime",
    "make_embedder",
    "make_reranker",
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


def make_embedder(settings: SemanticSettings) -> Embedder:
    """Construct the configured embedder: local Sentence Transformers or Cloudflare."""
    embedding = settings.embedding
    if embedding.backend == "local":
        return SentenceTransformersEmbedder(
            embedding.model_name,
            batch_size=embedding.batch_size,
            device=embedding.device,
            normalize=embedding.normalize,
            query_prefix=embedding.query_prefix,
        )
    if embedding.backend == "cloudflare":
        from atlas.embeddings.cloudflare import CloudflareEmbedder

        cf = settings.cloudflare
        if not cf.account_id or not cf.api_token:
            raise RuntimeError(
                "Cloudflare embedding backend requires "
                "ATLAS_SEMANTIC__CLOUDFLARE__ACCOUNT_ID and _API_TOKEN"
            )
        return CloudflareEmbedder(
            embedding.model_name,
            account_id=cf.account_id,
            api_token=cf.api_token,
            dim=embedding.dim,
            batch_size=embedding.batch_size,
            normalize=embedding.normalize,
            query_prefix=embedding.query_prefix,
            pooling=cf.pooling,
            timeout_seconds=cf.timeout_seconds,
        )
    raise ValueError(
        f"unknown embedding backend {embedding.backend!r}; expected 'local' or 'cloudflare'"
    )


def make_reranker(settings: SemanticSettings) -> Reranker:
    """Construct the configured reranker: local cross-encoder or Cloudflare."""
    config = settings.rerank
    if config.backend == "local":
        from atlas.ranking.rerank import CrossEncoderReranker

        return CrossEncoderReranker(
            config.model_name, batch_size=config.batch_size, device=config.device
        )
    if config.backend == "cloudflare":
        from atlas.embeddings.cloudflare import CloudflareReranker

        cf = settings.cloudflare
        if not cf.account_id or not cf.api_token:
            raise RuntimeError(
                "Cloudflare rerank backend requires "
                "ATLAS_SEMANTIC__CLOUDFLARE__ACCOUNT_ID and _API_TOKEN"
            )
        return CloudflareReranker(
            config.model_name,
            account_id=cf.account_id,
            api_token=cf.api_token,
            timeout_seconds=cf.timeout_seconds,
        )
    raise ValueError(f"unknown rerank backend {config.backend!r}; expected 'local' or 'cloudflare'")


def _build_runtime(services: Services) -> SemanticRuntime:
    settings = services.settings
    embedder: Embedder = services.embedder or make_embedder(settings.semantic)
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
    try:
        runtime.reranker = make_reranker(services.settings.semantic)
    except RuntimeError as error:
        raise ApiError(503, CODE_SEMANTIC_UNAVAILABLE, str(error)) from error
    return runtime.reranker
