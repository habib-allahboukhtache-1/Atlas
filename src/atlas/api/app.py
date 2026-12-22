"""The ATLAS HTTP API (ADR 014): app factory, versioned routes.

``create_app`` builds a fully wired FastAPI application. Production
constructs storage from typed settings; tests inject a throwaway stack
(SQLite + temp index) and the app never touches the environment.
Every route lives under ``/api/v1``; breaking changes get ``/api/v2``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from atlas.api.admin import router as admin_router
from atlas.api.analytics_routes import router as analytics_router
from atlas.api.errors import register_error_handlers
from atlas.api.observability import ObservabilityMiddleware
from atlas.api.routes import router as v1_router
from atlas.api.schemas import HealthResponse
from atlas.api.security import RateLimitMiddleware, SecureHeadersMiddleware
from atlas.api.services import Services
from atlas.config import load_settings
from atlas.indexing.index import Index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from atlas.analytics.store import EventStore
    from atlas.config import AtlasSettings
    from atlas.embeddings.service import Embedder
    from atlas.embeddings.store import VectorStore
    from atlas.jobs.queue import Queue
    from atlas.ranking.rerank import Reranker

__all__ = ["API_VERSION", "create_app"]

API_VERSION = "v1"


def _queue_from_settings(settings: AtlasSettings) -> Queue | None:
    """The configured API queue, or None when the job surface is closed.

    Imports stay local: Redis is an optional dependency and the lite
    profile must run without it installed.
    """
    if settings.queue.backend == "memory":
        from atlas.jobs.memory import InMemoryQueue

        return InMemoryQueue()
    if settings.queue.backend == "redis":
        import redis

        from atlas.jobs.redis_queue import RedisQueue

        client = redis.Redis.from_url(settings.queue.redis_url)
        return RedisQueue(client, prefix=settings.queue.prefix)
    return None


def create_app(
    *,
    settings: AtlasSettings | None = None,
    store: SqlDocumentStore | None = None,
    index: Index | None = None,
    content: ContentStore | None = None,
    engine: sa.Engine | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
    vector_store: VectorStore | None = None,
    queue: Queue | None = None,
    event_store: EventStore | None = None,
) -> FastAPI:
    """Build the API application.

    Any of ``store``/``index``/``content``/``engine`` may be injected
    (tests); whatever is missing is constructed from ``settings``
    (default: ``load_settings()``). The app disposes an engine it
    created itself. ``embedder``/``reranker``/``vector_store`` inject
    the Phase 7 semantic components the same way (the runtime itself
    is built lazily on the first semantic request).
    """
    resolved = load_settings() if settings is None else settings
    problems = resolved.startup_problems()
    if problems:
        raise ValueError("invalid ATLAS configuration:\n  - " + "\n  - ".join(problems))
    # The API enqueues admin jobs onto a queue chosen by configuration
    # (`queue.backend`): 'memory' for the lite profile (one process, no
    # external services), 'redis' when workers share it, 'none' leaves
    # the job routes an honest 503. An injected queue always wins.
    owns_queue = queue is None and resolved.queue.backend in ("memory", "redis")
    if queue is None:
        queue = _queue_from_settings(resolved)
    # An engine is only built when the store was not injected: tests pass
    # their own SQLite engine and never touch the configured database.
    needs_storage = store is None or index is None
    owns_engine = engine is None and needs_storage
    if owns_engine:
        engine = sa.create_engine(resolved.storage.database_url)
    assert engine is not None  # mypy: needs_storage implies engine is built
    resolved_store = store if store is not None else SqlDocumentStore(engine)
    resolved_index = index if index is not None else Index(resolved.storage.index_dir)
    resolved_content = (
        content if content is not None else ContentStore(resolved.storage.data_dir / "content")
    )
    services = Services(
        settings=resolved,
        store=resolved_store,
        index=resolved_index,
        content=resolved_content,
        engine=engine if owns_engine else None,
        embedder=embedder,
        reranker=reranker,
        vector_store=vector_store,
        queue=queue,
        event_store=event_store,
    )

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if owns_queue and queue is not None:
            queue.close()
        services.dispose()

    app = FastAPI(
        title="ATLAS Search API",
        version="0.1.0",
        description=(
            "ATLAS: an independent, from-scratch search engine. "
            "Lexical retrieval over a positional inverted index (Phase 4), "
            "semantic and hybrid retrieval over chunk embeddings (Phase 7)."
        ),
        lifespan=_lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.api.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        # Authorization: the admin surface (Phase 8/9) authenticates with
        # bearer tokens from the browser - without it every admin fetch
        # fails its CORS preflight.
        allow_headers=["Content-Type", "Authorization"],
    )
    app.state.services = services
    register_error_handlers(app)
    app.add_middleware(ObservabilityMiddleware)
    app.add_middleware(RateLimitMiddleware, settings=resolved.api.rate_limit)
    app.add_middleware(SecureHeadersMiddleware)

    @app.get(
        f"/api/{API_VERSION}/health",
        response_model=HealthResponse,
        tags=["meta"],
        summary="Liveness probe",
    )
    def health() -> HealthResponse:
        return HealthResponse()

    app.include_router(v1_router, prefix=f"/api/{API_VERSION}")
    app.include_router(admin_router, prefix=f"/api/{API_VERSION}")
    app.include_router(analytics_router, prefix=f"/api/{API_VERSION}")
    return app
