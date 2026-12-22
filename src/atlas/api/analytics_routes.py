"""Analytics admin routes (Phase 9, item 3): the control room's data.

Every route is token-protected with role checks (same auth as
admin.py: viewer reads, operator writes) and returns aggregates
computed from real stored data - events, the live index, the job
queue and committed evaluation reports. Empty datasets return empty
structures, never placeholder rows.

Time ranges are ``from``/``to`` ISO query parameters (default: the
last 24 hours) plus ``bucket_seconds`` (default 3600).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Header, Query, Request

from atlas.api.admin import _VIEWER, _require
from atlas.api.errors import CODE_NOT_FOUND, ApiError
from atlas.ingestion.source import domain_of

if TYPE_CHECKING:
    from atlas.api.services import Services

__all__ = ["router"]

router = APIRouter(prefix="/admin/analytics", tags=["admin"])


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


def _window(
    from_iso: str | None, to_iso: str | None, bucket_seconds: int
) -> tuple[datetime, datetime, int]:
    if bucket_seconds <= 0:
        raise ApiError(422, "validation_error", "bucket_seconds must be positive")
    end = datetime.now(UTC) if to_iso is None else _parse(to_iso)
    start = end - timedelta(hours=24) if from_iso is None else _parse(from_iso)
    if start >= end:
        raise ApiError(422, "validation_error", "from must be before to")
    return start, end, bucket_seconds


def _parse(value: str) -> datetime:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise ApiError(422, "validation_error", f"invalid ISO timestamp: {value!r}") from None
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def _event_store(services: Services):  # type: ignore[no-untyped-def]
    if services.event_store is None:
        raise ApiError(503, "analytics_unavailable", "analytics event store is not configured")
    return services.event_store


@router.get("/search")
def analytics_search(
    request: Request,
    authorization: str | None = Header(default=None),
    from_iso: str | None = Query(default=None, alias="from"),
    to_iso: str | None = Query(default=None, alias="to"),
    bucket_seconds: int = Query(default=3600, ge=1),
    include_synthetic: bool = Query(default=True),
) -> dict[str, Any]:
    """Search analytics: totals, series, top/zero-result queries,
    method usage, latency percentiles by method, CTR (viewer)."""
    _require(request, authorization, _VIEWER)
    services = _services(request)
    start, end, bucket = _window(from_iso, to_iso, bucket_seconds)
    data = _event_store(services).search_analytics(
        start=start, end=end, bucket_seconds=bucket, include_synthetic=include_synthetic
    )
    return {
        "window": {"from": start.isoformat(), "to": end.isoformat(), "bucket_seconds": bucket},
        "include_synthetic": include_synthetic,
        "query_text_stored": services.settings.analytics.store_query_text,
        "total_searches": data.total_searches,
        "series": [{"bucket": key, "count": count} for key, count in data.series],
        "top_queries": [{"query": q, "count": n} for q, n in data.top_queries],
        "zero_result_queries": [{"query": q, "count": n} for q, n in data.zero_result_queries],
        "method_usage": [{"method": m, "count": n} for m, n in data.method_usage],
        "latency_by_method": [
            {"method": m, "n": n, "p50_ms": p50, "p95_ms": p95, "p99_ms": p99}
            for m, n, p50, p95, p99 in data.latency_by_method
        ],
        "cache_hit_rate": data.cache_hit_rate,
        "click_through_rate": data.click_through_rate,
    }


@router.get("/index")
def analytics_index(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Index analytics from the live index + document store (viewer)."""
    _require(request, authorization, _VIEWER)
    services = _services(request)
    services.index.reload_if_stale()
    stats = services.index.get_stats()

    vocabulary: set[str] = set()
    postings = 0
    for field_name in sorted(stats.fields):
        for term in services.index.terms(field_name):
            vocabulary.add(term)
            postings += services.index.document_frequency(field_name, term)

    by_domain: dict[str, int] = {}
    for document in services.store.all_documents():
        domain = domain_of(document.canonical_source)
        by_domain[domain] = by_domain.get(domain, 0) + 1

    segments = services.index.segment_table()
    return {
        "num_docs": stats.num_docs,
        "manifest_version": services.index.manifest_version,
        "commit_hash": services.index.commit_hash,
        "vocabulary_size": len(vocabulary),
        "postings": postings,
        "disk_bytes": sum(int(row["bytes"]) for row in segments),  # type: ignore[call-overload]
        "segments": segments,
        "fields": {
            name: {
                "doc_count": field.doc_count,
                "total_tokens": field.total_tokens,
                "avg_length": field.avg_length,
            }
            for name, field in sorted(stats.fields.items())
        },
        "documents_per_domain": [
            {"domain": domain, "documents": count}
            for domain, count in sorted(by_domain.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "version_history_note": (
            "The index keeps only its current manifest (atomic replace); "
            "per-commit history is not retained on disk."
        ),
    }


@router.get("/crawl")
def analytics_crawl(
    request: Request,
    authorization: str | None = Header(default=None),
    from_iso: str | None = Query(default=None, alias="from"),
    to_iso: str | None = Query(default=None, alias="to"),
) -> dict[str, Any]:
    """Crawler analytics from stored crawl events + live queue (viewer)."""
    _require(request, authorization, _VIEWER)
    services = _services(request)
    start, end, _bucket = _window(from_iso, to_iso, 3600)

    aggregate: dict[str, Any] = {
        "urls_processed": 0,
        "status_distribution": [],
        "outcome_distribution": [],
        "domain_distribution": [],
    }
    if services.event_store is not None:
        aggregate = _event_store(services).crawl_analytics(start=start, end=end)
    duration_s = (end - start).total_seconds()
    outcome_counts = dict(aggregate["outcome_distribution"])

    queue_stats = None
    if services.queue is not None:
        stats = services.queue.stats()
        queue_stats = {
            "queued": stats.queued,
            "running": stats.running,
            "failed": stats.failed,
            "succeeded": stats.succeeded,
            "dead": stats.dead,
        }

    processed = int(aggregate["urls_processed"])
    return {
        "window": {"from": start.isoformat(), "to": end.isoformat()},
        "urls_processed": processed,
        "success": outcome_counts.get("fetched", 0),
        "not_modified": outcome_counts.get("not_modified", 0),
        "blocked": outcome_counts.get("blocked", 0),
        "failures": outcome_counts.get("error", 0),
        "status_distribution": [
            {"status": status, "count": count} for status, count in aggregate["status_distribution"]
        ],
        "outcome_distribution": [
            {"outcome": outcome, "count": count}
            for outcome, count in aggregate["outcome_distribution"]
        ],
        "domain_distribution": [
            {"domain": domain, "count": count} for domain, count in aggregate["domain_distribution"]
        ],
        "throughput_per_second": (processed / duration_s) if duration_s > 0 else 0.0,
        "queue": queue_stats,
    }


@router.get("/health")
def analytics_health(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """System health: workers, queue, error rate, latest failures (viewer)."""
    _require(request, authorization, _VIEWER)
    services = _services(request)
    from atlas.analytics.metrics import metrics
    from atlas.jobs.redis_queue import RedisQueue

    registry = metrics()
    requests_total = registry.counter(
        "atlas_http_requests_total", "HTTP requests by route and status."
    ).total()
    errors_total = registry.counter("atlas_http_errors_total", "HTTP 5xx responses.").total()

    workers_alive: int | None = None
    queue_depth: dict[str, int] | None = None
    latest_failures: list[dict[str, Any]] = []
    if services.queue is not None:
        stats = services.queue.stats()
        queue_depth = {
            "queued": stats.queued,
            "running": stats.running,
            "failed": stats.failed,
            "dead": stats.dead,
        }
        latest_failures = [
            {
                "id": job.id,
                "job_type": job.job_type,
                "error": job.error,
                "attempts": job.attempts,
                "updated_at": job.updated_at.isoformat(),
            }
            for job in services.queue.dead_letters(limit=10)
        ]
        if isinstance(services.queue, RedisQueue):
            prefix = services.queue.prefix
            workers_alive = sum(
                1 for _key in services.queue.client.scan_iter(match=f"{prefix}:worker:heartbeat:*")
            )

    services.index.reload_if_stale()
    return {
        "workers_alive": workers_alive,
        "queue_depth": queue_depth,
        "error_rate": (errors_total / requests_total) if requests_total else 0.0,
        "requests_total": requests_total,
        "errors_total": errors_total,
        "latest_failures": latest_failures,
        "index": {
            "num_docs": services.index.num_docs,
            "segments": services.index.segment_count,
            "manifest_version": services.index.manifest_version,
        },
    }


# Repository root, anchored at this file - never at the process cwd
# (the API may be started from anywhere, e.g. frontend/ during e2e).
_REPO_ROOT = Path(__file__).resolve().parents[3]


def _report_paths(services: Services) -> list[Path]:
    roots = [
        _REPO_ROOT / "docs" / "benchmarks",
        services.settings.storage.reports_dir,
        _REPO_ROOT / "reports" / "lab",
    ]
    found: list[Path] = []
    for root in roots:
        if root.exists():
            found.extend(sorted(root.rglob("report.json")))
            found.extend(sorted(root.rglob("*.json")) if root.name == "lab" else [])
    return [path for path in found if path.is_file()]


def _report_summary(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    config = data.get("config", {})
    stamps = data.get("stamps", {})
    summary = data.get("summary", {})
    ndcg = (summary.get("ndcg_at_k") or {}).get("mean")
    mrr = (summary.get("reciprocal_rank") or {}).get("mean")
    map_value = (summary.get("average_precision") or {}).get("mean")
    latency = data.get("latency") or {}
    return {
        "id": path.as_posix(),
        "path": str(path),
        "dataset": config.get("dataset"),
        "method": config.get("method"),
        "split": config.get("split"),
        "k": config.get("k"),
        "git_commit": stamps.get("git_commit"),
        "timestamp": stamps.get("timestamp"),
        "ndcg": ndcg,
        "mrr": mrr,
        "map": map_value,
        "p50_ms": latency.get("p50_ms"),
        "p95_ms": latency.get("p95_ms"),
        "p99_ms": latency.get("p99_ms"),
        "failures": data.get("failures"),
    }


@router.get("/evaluation")
def analytics_evaluation(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Evaluation history: every committed report with its key numbers."""
    _require(request, authorization, _VIEWER)
    services = _services(request)
    reports = [
        entry for path in _report_paths(services) if (entry := _report_summary(path)) is not None
    ]
    reports.sort(key=lambda entry: str(entry.get("timestamp") or ""), reverse=True)
    return {"reports": reports}


@router.post("/evaluation/run", status_code=202)
def analytics_evaluation_run(
    request: Request,
    body: dict[str, Any],
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Enqueue a REAL lab evaluation with the given parameters (operator).

    Validates through LabParams (so a bad method/split/benchmark is a 422
    before any job exists), then enqueues an ``eval`` job; the report is
    fetched by job id once the worker has run the experiment runner.
    """
    from atlas.api.admin import _OPERATOR
    from atlas.evaluation.lab import LabParams

    _require(request, authorization, _OPERATOR)
    queue = _queue_or_503(request)
    try:
        params = LabParams.model_validate(body)
    except ValueError as error:
        raise ApiError(422, "validation_error", str(error)) from None
    job = queue.enqueue("eval", params.model_dump(mode="json"))
    return {"job_id": job.id, "status": job.status.value, "params": params.model_dump(mode="json")}


@router.get("/evaluation/reports/{job_id}")
def analytics_evaluation_report(
    request: Request,
    job_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """One lab report by job id, or the job's real status while pending."""
    _require(request, authorization, _VIEWER)
    from atlas.evaluation.lab import load_lab_report

    report = load_lab_report(job_id)
    if report is not None:
        return {"ready": True, "job_id": job_id, "report": report}
    services = _services(request)
    queue = services.queue
    job = queue.get(job_id) if queue is not None else None
    if job is None:
        raise ApiError(404, CODE_NOT_FOUND, f"no lab report or job for {job_id}")
    return {
        "ready": False,
        "job_id": job_id,
        "status": job.status.value,
        "attempts": job.attempts,
        "error": job.error,
    }


@router.get("/evaluation/lab")
def analytics_evaluation_lab_history(
    request: Request,
    authorization: str | None = Header(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    """Saved lab reports, newest first (summaries only)."""
    _require(request, authorization, _VIEWER)
    from atlas.evaluation.lab import LAB_REPORTS_DIR, load_lab_report, report_summary

    paths = sorted(
        LAB_REPORTS_DIR.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True
    )[:limit]
    entries = []
    for path in paths:
        report = load_lab_report(path.stem)
        if report is not None:
            entries.append({"job_id": path.stem, **report_summary(report)})
    return {"reports": entries}


def _queue_or_503(request: Request):  # type: ignore[no-untyped-def]
    from atlas.api.admin import _queue_for

    return _queue_for(request)


@router.get("/evaluation/diff")
def analytics_evaluation_diff(
    request: Request,
    authorization: str | None = Header(default=None),
    a: str = Query(description="First report path (id from /evaluation)."),
    b: str = Query(description="Second report path."),
) -> dict[str, Any]:
    """Per-query diff of two reports (A vs B) on NDCG@10."""
    _require(request, authorization, _VIEWER)
    path_a, path_b = Path(a), Path(b)
    for path in (path_a, path_b):
        if not path.is_file():
            raise ApiError(404, CODE_NOT_FOUND, f"report not found: {path}")
    data_a = json.loads(path_a.read_text(encoding="utf-8"))
    data_b = json.loads(path_b.read_text(encoding="utf-8"))

    def ndcg_by_query(data: dict[str, Any]) -> dict[str, float]:
        out: dict[str, float] = {}
        for outcome in data.get("per_query", []):
            metric = (outcome.get("metrics") or {}).get("ndcg_at_k")
            if metric is not None:
                out[str(outcome.get("query_id"))] = float(metric)
        return out

    values_a = ndcg_by_query(data_a)
    values_b = ndcg_by_query(data_b)
    shared = sorted(values_a.keys() & values_b.keys())
    rows: list[dict[str, float | str]] = [
        {
            "query_id": query_id,
            "a": values_a[query_id],
            "b": values_b[query_id],
            "delta": values_b[query_id] - values_a[query_id],
        }
        for query_id in shared
    ]
    rows.sort(key=lambda row: float(row["delta"]))
    method_a = (data_a.get("config") or {}).get("method")
    method_b = (data_b.get("config") or {}).get("method")
    return {
        "a": {"path": str(path_a), "method": method_a},
        "b": {"path": str(path_b), "method": method_b},
        "shared_queries": len(rows),
        "mean_delta": (sum(float(row["delta"]) for row in rows) / len(rows) if rows else None),
        "worst": rows[:10],
        "best": list(reversed(rows[-10:])),
    }
