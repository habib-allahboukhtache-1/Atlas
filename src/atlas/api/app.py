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

from atlas.api.errors import register_error_handlers
from atlas.api.routes import router as v1_router
from atlas.api.schemas import HealthResponse
from atlas.api.services import Services
from atlas.config import load_settings
from atlas.indexing.index import Index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from atlas.config import AtlasSettings

__all__ = ["API_VERSION", "create_app"]

API_VERSION = "v1"


def create_app(
    *,
    settings: AtlasSettings | None = None,
    store: SqlDocumentStore | None = None,
    index: Index | None = None,
    content: ContentStore | None = None,
    engine: sa.Engine | None = None,
) -> FastAPI:
    """Build the API application.

    Any of ``store``/``index``/``content``/``engine`` may be injected
    (tests); whatever is missing is constructed from ``settings``
    (default: ``load_settings()``). The app disposes an engine it
    created itself.
    """
    resolved = load_settings() if settings is None else settings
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
    )

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        services.dispose()

    app = FastAPI(
        title="ATLAS Search API",
        version="0.1.0",
        description=(
            "ATLAS: an independent, from-scratch search engine. "
            "Lexical retrieval over a positional inverted index (Phase 4 surface)."
        ),
        lifespan=_lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.api.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    app.state.services = services
    register_error_handlers(app)

    @app.get(
        f"/api/{API_VERSION}/health",
        response_model=HealthResponse,
        tags=["meta"],
        summary="Liveness probe",
    )
    def health() -> HealthResponse:
        return HealthResponse()

    app.include_router(v1_router, prefix=f"/api/{API_VERSION}")
    return app
