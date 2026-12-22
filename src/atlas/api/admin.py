"""Admin routes (Phase 8, item 9): crawl/ingest/index control.

Every admin route is token-protected with role checks (PLAN Phase 9
auth, required here by the Phase 8 brief):

- ``Authorization: Bearer <token>``; the tokens come from the
  environment (``ATLAS_API__ADMIN_TOKEN`` operator,
  ``ATLAS_API__ADMIN_READ_TOKEN`` viewer) - never from code.
- Missing/invalid token -> 401 ``unauthorized``; a valid viewer
  token on a write route -> 403 ``forbidden``; every route checks.
- No tokens configured -> the whole admin surface answers 503
  ``admin_disabled`` (closed by default, like the crawl allowlist).

Routes::

    POST /api/v1/admin/crawl        {seed_urls, max_pages} -> enqueue crawl
    POST /api/v1/admin/ingest       {url} -> enqueue URL submission
    GET  /api/v1/admin/crawl/jobs   ?status=&job_type=&limit=
    GET  /api/v1/admin/index/status

Jobs are enqueued on the injected queue (Redis in production,
in-memory in tests); no route runs a crawl itself - workers do.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Header, Query, Request, Response
from pydantic import BaseModel, Field

from atlas.api.errors import CODE_NOT_FOUND, ApiError
from atlas.jobs.models import JobStatus
from atlas.pipeline.stages import CRAWL, SUBMIT_URL

if TYPE_CHECKING:
    from atlas.api.services import Services

__all__ = ["AdminCrawlRequest", "AdminIngestRequest", "router"]

CODE_UNAUTHORIZED = "unauthorized"
CODE_FORBIDDEN = "forbidden"
CODE_ADMIN_DISABLED = "admin_disabled"
CODE_QUEUE_UNAVAILABLE = "queue_unavailable"

router = APIRouter(prefix="/admin", tags=["admin"])

_OPERATOR = "operator"
_VIEWER = "viewer"
_RANK = {_VIEWER: 0, _OPERATOR: 1}


class AdminCrawlRequest(BaseModel):
    seed_urls: list[str] = Field(min_length=1)
    max_pages: int = Field(default=20, ge=1)


class AdminIngestRequest(BaseModel):
    url: str = Field(min_length=1)


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


def _require(request: Request, authorization: str | None, needed: str) -> str:
    """Validate the bearer token and return the caller's role.

    In public DEMO mode (ADR 029) operator actions are refused outright,
    and an optional separate demo token grants a read-only role.
    """
    settings = _services(request).settings
    api = settings.api
    demo = settings.demo
    if api.admin_token is None and api.admin_read_token is None and demo.admin_token is None:
        raise ApiError(503, CODE_ADMIN_DISABLED, "admin API disabled: no tokens configured")
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    role: str | None = None
    if token and token == api.admin_token:
        role = _OPERATOR
    elif token and (
        token == api.admin_read_token
        or (demo.admin_token is not None and token == demo.admin_token)
    ):
        role = _VIEWER
    if role is None:
        raise ApiError(401, CODE_UNAUTHORIZED, "missing or invalid admin token")
    if demo.mode and needed == _OPERATOR:
        raise ApiError(
            403,
            "demo_read_only",
            "the public demo is read-only: crawl, ingest and index changes are disabled",
        )
    if _RANK[role] < _RANK[needed]:
        raise ApiError(403, CODE_FORBIDDEN, f"role {role!r} cannot perform this action")
    return role


def _queue_for(request: Request):  # type: ignore[no-untyped-def]
    queue = _services(request).queue
    if queue is None:
        raise ApiError(503, CODE_QUEUE_UNAVAILABLE, "job queue is not configured")
    return queue


@router.post("/crawl", status_code=202)
def admin_crawl(
    request: Request,
    body: AdminCrawlRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Enqueue a crawl job for the given seeds (operator only)."""
    _require(request, authorization, _OPERATOR)
    queue = _queue_for(request)
    job = queue.enqueue(
        CRAWL,
        {"seed_urls": body.seed_urls, "max_pages": body.max_pages},
        idempotency_key=f"crawl:{','.join(sorted(body.seed_urls))}",
    )
    return {"job_id": job.id, "status": job.status.value}


@router.post("/ingest", status_code=202)
def admin_ingest(
    request: Request,
    body: AdminIngestRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Enqueue direct URL submission (operator only)."""
    _require(request, authorization, _OPERATOR)
    queue = _queue_for(request)
    job = queue.enqueue(SUBMIT_URL, {"url": body.url}, idempotency_key=f"submit:{body.url}")
    return {"job_id": job.id, "status": job.status.value}


@router.get("/crawl/jobs")
def admin_jobs(
    request: Request,
    authorization: str | None = Header(default=None),
    status: str | None = Query(default=None, description="Filter by job status."),
    job_type: str | None = Query(default=None, description="Filter by job type."),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, object]:
    """Recent jobs from the queue (viewer or operator)."""
    _require(request, authorization, _VIEWER)
    queue = _queue_for(request)
    parsed_status: JobStatus | None = None
    if status is not None:
        try:
            parsed_status = JobStatus(status)
        except ValueError:
            raise ApiError(
                422,
                "validation_error",
                f"unknown job status {status!r}; known: {[s.value for s in JobStatus]}",
            ) from None
    jobs = queue.list_jobs(status=parsed_status, job_type=job_type, limit=limit)
    return {
        "jobs": [
            {
                "id": job.id,
                "job_type": job.job_type,
                "status": job.status.value,
                "attempts": job.attempts,
                "max_attempts": job.max_attempts,
                "error": job.error,
                "created_at": job.created_at.isoformat(),
                "updated_at": job.updated_at.isoformat(),
            }
            for job in jobs
        ],
        "stats": {
            "queued": queue.stats().queued,
            "running": queue.stats().running,
            "failed": queue.stats().failed,
            "succeeded": queue.stats().succeeded,
            "dead": queue.stats().dead,
        },
    }


@router.post("/crawl/jobs/{job_id}/retry")
def admin_job_retry(
    request: Request,
    job_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Re-queue one dead-lettered job (operator)."""
    _require(request, authorization, _OPERATOR)
    queue = _queue_for(request)
    revived = queue.retry_dead(job_id)
    if revived is None:
        raise ApiError(404, CODE_NOT_FOUND, f"{job_id} is not a dead job")
    return {"job_id": revived.id, "status": revived.status.value}


@router.post("/crawl/jobs/purge")
def admin_jobs_purge(
    request: Request,
    authorization: str | None = Header(default=None),
    status: str | None = Query(default=None, description="only this status"),
) -> dict[str, object]:
    """Delete jobs (operator): all, or one status (e.g. dead)."""
    _require(request, authorization, _OPERATOR)
    queue = _queue_for(request)
    parsed: JobStatus | None = None
    if status is not None:
        try:
            parsed = JobStatus(status)
        except ValueError:
            raise ApiError(422, "validation_error", f"unknown job status {status!r}") from None
    removed = queue.purge(status=parsed)
    return {"purged": removed}


@router.get("/documents")
def admin_documents(
    request: Request,
    authorization: str | None = Header(default=None),
    status: str | None = Query(default=None, description="extraction status filter"),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, object]:
    """Document table for the control room (viewer).

    Reads the real metadata store: extraction status per document plus
    the near-duplicate registry size. No placeholder rows.
    """
    _require(request, authorization, _VIEWER)
    services = _services(request)
    documents = services.store.all_documents()
    if status is not None:
        documents = [doc for doc in documents if doc.extraction_status.value == status]
    documents = documents[:limit]
    return {
        "total": services.store.count(),
        "documents": [
            {
                "id": str(doc.id),
                "title": doc.title,
                "source": doc.canonical_source,
                "content_kind": doc.content_kind.value,
                "language": doc.language,
                "extraction_status": doc.extraction_status.value,
                "published_at": doc.published_at.isoformat() if doc.published_at else None,
                "updated_at": doc.updated_at.isoformat(),
            }
            for doc in documents
        ],
    }


@router.post("/documents/{doc_id}/recrawl", status_code=202)
def admin_recrawl(
    request: Request,
    doc_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Re-crawl a document's canonical source (operator)."""
    import uuid as uuid_module

    from atlas.pipeline.stages import SUBMIT_URL

    _require(request, authorization, _OPERATOR)
    services = _services(request)
    try:
        document = services.store.get(uuid_module.UUID(doc_id))
    except ValueError:
        document = None
    if document is None:
        raise ApiError(404, CODE_NOT_FOUND, f"unknown document id: {doc_id}")
    queue = _queue_for(request)
    job = queue.enqueue(
        SUBMIT_URL,
        {"url": document.canonical_source},
        idempotency_key=f"submit:{document.canonical_source}",
    )
    return {"job_id": job.id, "url": document.canonical_source}


@router.post("/index/merge")
def admin_index_merge(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Merge all segments into one (operator) - a real index commit."""
    _require(request, authorization, _OPERATOR)
    services = _services(request)
    before = services.index.segment_count
    services.index.merge_all()
    return {
        "segments_before": before,
        "segments_after": services.index.segment_count,
        "manifest_version": services.index.manifest_version,
    }


@router.post("/index/rebuild", status_code=202)
def admin_index_rebuild(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Enqueue a full index rebuild job (operator)."""
    from atlas.pipeline.stages import REBUILD_INDEX

    _require(request, authorization, _OPERATOR)
    queue = _queue_for(request)
    job = queue.enqueue(REBUILD_INDEX, {})
    return {"job_id": job.id, "status": job.status.value}


@router.post("/crawl/pause")
def admin_crawl_pause(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Pause claiming new jobs (operator; running jobs finish)."""
    _require(request, authorization, _OPERATOR)
    _queue_for(request).set_paused(True)
    return {"paused": True}


@router.post("/crawl/resume")
def admin_crawl_resume(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Resume claiming jobs (operator)."""
    _require(request, authorization, _OPERATOR)
    _queue_for(request).set_paused(False)
    return {"paused": False}


_SECRET_FIELDS = frozenset(
    {"admin_token", "admin_read_token", "hash_salt", "database_url", "qdrant_api_key", "api_token"}
)


@router.get("/config")
def admin_config(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Typed settings, read-only, secrets redacted (viewer).

    v0.4 changes nothing at runtime: every setting is deployment
    configuration (env + restart). The view exists so operators can
    SEE the effective configuration; there is no write route, so there
    is nothing to log.
    """
    _require(request, authorization, _VIEWER)
    services = _services(request)
    dump = services.settings.to_run_config()

    def redact(node: object, path: str = "") -> object:
        if isinstance(node, dict):
            return {
                key: (
                    "<redacted>"
                    if key in _SECRET_FIELDS
                    else redact(value, f"{path}.{key}" if path else key)
                )
                for key, value in node.items()
            }
        return node

    return {
        "read_only": True,
        "note": "Settings come from the environment and are applied at startup; "
        "nothing is changeable at runtime in v0.4.",
        "settings": redact(dump),
    }


@router.get("/metrics", include_in_schema=True)
def admin_metrics(
    request: Request,
    authorization: str | None = Header(default=None),
) -> Response:
    """Prometheus-text metrics (authenticated: metrics reveal traffic).

    Every gauge is read from live system state at scrape time
    (ADR 026): queue depth, index size, worker heartbeats, cache,
    process CPU and Python heap.
    """
    _require(request, authorization, _VIEWER)
    if not _services(request).settings.analytics.metrics_enabled:
        raise ApiError(503, "metrics_disabled", "metrics are disabled in settings")
    from atlas.api.observability import render_metrics

    return Response(
        content=render_metrics(_services(request)),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@router.get("/index/status")
def admin_index_status(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    """Live index identity and size (viewer or operator)."""
    _require(request, authorization, _VIEWER)
    services = _services(request)
    services.index.reload_if_stale()
    stats = services.index.get_stats()
    return {
        "num_docs": stats.num_docs,
        "segments": services.index.segment_count,
        "manifest_version": services.index.manifest_version,
        "fields": {
            name: {"doc_count": field.doc_count, "total_tokens": field.total_tokens}
            for name, field in sorted(stats.fields.items())
        },
    }
