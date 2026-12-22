"""The ``/api/v1`` routes (ADR 014).

Routes are thin: they read ``request.app.state.services``, call into
the engine/query layers and shape typed responses. No retrieval or
storage logic lives here.
"""

from __future__ import annotations

from datetime import date  # noqa: TC003 - FastAPI resolves annotations at runtime
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import JSONResponse

from atlas.api.documents import find_similar, get_document
from atlas.api.schemas import (
    AutocompleteResponse,
    ClickRequest,
    DocumentResponse,
    FieldStatsResponse,
    IndexStatsResponse,
    SearchRequest,
    SearchResponse,
    SimilarResponse,
    SuggestionResponse,
)
from atlas.api.search_service import complete, run_search, suggest

if TYPE_CHECKING:
    from atlas.api.services import Services

__all__ = ["router"]

router = APIRouter()


@router.get(
    "/ready",
    tags=["meta"],
    summary="Readiness: real dependency state (DB, index, queue, vectors)",
)
def ready(request: Request) -> JSONResponse:
    """Readiness for orchestrators and cold-start warmers (addendum).

    200 when the document store and index are usable; 503 with the
    per-dependency detail otherwise. Neon/postgres scale-to-zero wakes
    up on the first connection, so the DB check retries with backoff.
    Optional dependencies (Redis queue, Qdrant) are reported but do not
    fail readiness when not configured.
    """
    services: Services = request.app.state.services
    resilience = services.settings.resilience
    dependencies: dict[str, dict[str, object]] = {}

    db_ok, db_error = services.store.ping(
        attempts=resilience.connect_attempts,
        backoff_seconds=resilience.connect_backoff_seconds,
    )
    dependencies["database"] = {"ok": db_ok, "error": db_error}

    services.index.reload_if_stale()
    dependencies["index"] = {
        "ok": (services.index.root / "manifest.json").exists(),
        "documents": services.index.num_docs,
        "manifest_version": services.index.manifest_version,
    }

    queue = services.queue
    if queue is None:
        dependencies["queue"] = {"ok": True, "state": "not_configured"}
    else:
        from atlas.jobs.redis_queue import RedisQueue

        if isinstance(queue, RedisQueue):
            try:
                queue.client.ping()
                dependencies["queue"] = {"ok": True, "state": "ready"}
            except Exception as error:
                dependencies["queue"] = {"ok": False, "error": str(error)}
        else:
            dependencies["queue"] = {"ok": True, "state": type(queue).__name__}

    vector = services.settings.semantic.vector
    if vector.backend == "qdrant" and vector.qdrant_url:
        from qdrant_client import QdrantClient

        try:
            probe = QdrantClient(url=vector.qdrant_url, api_key=vector.qdrant_api_key, timeout=5)
            probe.get_collections()
            probe.close()
            dependencies["vectors"] = {"ok": True, "state": "ready"}
        except Exception as error:
            dependencies["vectors"] = {"ok": False, "error": str(error)}
    else:
        dependencies["vectors"] = {"ok": True, "state": "not_configured"}

    required_ok = bool(dependencies["database"]["ok"]) and bool(dependencies["index"]["ok"])
    return JSONResponse(
        status_code=200 if required_ok else 503,
        content={
            "status": "ready" if required_ok else "not_ready",
            "dependencies": dependencies,
        },
    )


@router.get(
    "/index/stats",
    response_model=IndexStatsResponse,
    tags=["index"],
    summary="Live index statistics (real numbers only)",
)
def index_stats(request: Request) -> IndexStatsResponse:
    services: Services = request.app.state.services
    stats = services.index.get_stats()
    return IndexStatsResponse(
        num_docs=stats.num_docs,
        segment_count=services.index.segment_count,
        manifest_version=services.index.manifest_version,
        fields={
            name: FieldStatsResponse(
                doc_count=field.doc_count,
                total_tokens=field.total_tokens,
                avg_length=field.avg_length,
            )
            for name, field in sorted(stats.fields.items())
        },
    )


@router.get(
    "/search",
    response_model=SearchResponse,
    tags=["search"],
    summary="Search the index (BM25 by default)",
)
def search_get(
    request: Request,
    query: str = Query(min_length=1, description="The user's query text."),
    method: Literal[
        "boolean", "tfidf", "bm25", "bm25f", "semantic", "hybrid", "hybrid_rerank"
    ] = Query(default="bm25", description="Retrieval method (Phase 4 + Phase 7 surface)."),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1),
    explain: bool = Query(default=False, description="Attach the score breakdown."),
    domain: str | None = Query(
        default=None, description="Domain filter (ADR 016); exact match, case-insensitive."
    ),
    date_from: date | None = Query(
        default=None, description="Inclusive earliest published day (UTC)."
    ),
    date_to: date | None = Query(default=None, description="Inclusive latest published day (UTC)."),
    content_kind: str | None = Query(default=None, description="Content type, e.g. 'text/html'."),
    language: str | None = Query(default=None, description="Language, e.g. 'en'."),
    synthetic: bool = Header(
        default=False,
        alias="X-Atlas-Synthetic",
        description="Load-script traffic marker (never a real user).",
    ),
) -> SearchResponse:
    services: Services = request.app.state.services
    return run_search(
        services,
        SearchRequest(
            query=query,
            method=method,
            page=page,
            page_size=page_size,
            explain=explain,
            domain=domain,
            date_from=date_from,
            date_to=date_to,
            content_kind=content_kind,
            language=language,
        ),
        synthetic=synthetic,
    )


@router.post(
    "/search",
    response_model=SearchResponse,
    tags=["search"],
    summary="Search the index (JSON body flavor)",
)
def search_post(
    request: Request,
    body: SearchRequest,
    synthetic: bool = Header(default=False, alias="X-Atlas-Synthetic"),
) -> SearchResponse:
    services: Services = request.app.state.services
    return run_search(services, body, synthetic=synthetic)


@router.post(
    "/search/click",
    status_code=204,
    tags=["search"],
    summary="Record a result click (opt-in tracking; 204 either way)",
)
def search_click(request: Request, body: ClickRequest) -> Response:
    """Record one click joined to its search by request_id (ADR 025).

    Always 204: whether tracking is enabled is an operator setting, and
    a disabled deployment must not turn a UI click into an error. The
    event is stored only when click tracking is on.
    """
    import uuid as uuid_module

    from atlas.analytics.events import ClickEvent

    services: Services = request.app.state.services
    try:
        doc_id = uuid_module.UUID(body.doc_id)
    except ValueError:
        from atlas.api.errors import CODE_VALIDATION_ERROR, ApiError

        raise ApiError(422, CODE_VALIDATION_ERROR, f"invalid document id: {body.doc_id}") from None
    if services.settings.analytics.click_tracking and services.event_store is not None:
        services.event_store.record_click(
            ClickEvent(
                request_id=body.request_id,
                doc_id=doc_id,
                rank=body.rank,
                synthetic=body.synthetic,
            )
        )
    return Response(status_code=204)


@router.get(
    "/documents/{doc_id}",
    response_model=DocumentResponse,
    tags=["documents"],
    summary="One document: metadata + cleaned content",
)
def document_get(request: Request, doc_id: str) -> DocumentResponse:
    services: Services = request.app.state.services
    return get_document(services, doc_id)


@router.get(
    "/documents/{doc_id}/similar",
    response_model=SimilarResponse,
    tags=["documents"],
    summary="Lexically similar documents (BM25 over the document's own top terms)",
)
def document_similar(
    request: Request,
    doc_id: str,
    limit: int = Query(default=10, ge=1, le=20, description="Max similar documents."),
) -> SimilarResponse:
    services: Services = request.app.state.services
    return find_similar(services, doc_id, limit)


@router.get(
    "/suggestions",
    response_model=SuggestionResponse,
    tags=["search"],
    summary="Spelling suggestions for a query, without searching",
)
def suggestions_get(
    request: Request,
    query: str = Query(min_length=1, description="The user's query text."),
) -> SuggestionResponse:
    services: Services = request.app.state.services
    return suggest(services, query)


@router.get(
    "/autocomplete",
    response_model=AutocompleteResponse,
    tags=["search"],
    summary="Prefix completions: vocabulary terms + popular past queries",
)
def autocomplete_get(
    request: Request,
    prefix: str = Query(default="", max_length=64, description="Prefix to complete."),
    limit: int = Query(default=10, ge=1, le=20),
) -> AutocompleteResponse:
    services: Services = request.app.state.services
    return complete(services, prefix, limit)
