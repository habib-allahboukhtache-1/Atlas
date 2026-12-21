"""Request metrics + structured logs for the API (Phase 9, ADR 026).

`ObservabilityMiddleware` measures every HTTP request: count and
duration by route (cardinality-bounded path: first four segments,
so document UUIDs never become labels), status class, and stamps a
random ``request_id`` (already returned to clients in search
responses) into a ContextVar for log correlation. One JSON log line
per request carries the same fields as the metric labels.

The ``/metrics`` exposition is assembled at scrape time by
`render_metrics`, which reads *live* state (queue depth, index size,
worker heartbeats, cache counters, process CPU and Python heap) - a
scrape is therefore a real measurement, never a cached number.
"""

from __future__ import annotations

import json
import logging
import time
import tracemalloc
from contextvars import ContextVar
from typing import TYPE_CHECKING

from starlette.middleware.base import BaseHTTPMiddleware

from atlas.analytics.metrics import metrics

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastapi import Request, Response

__all__ = [
    "REQUEST_ID",
    "JsonFormatter",
    "ObservabilityMiddleware",
    "configure_json_logging",
    "render_metrics",
]

logger = logging.getLogger("atlas.api")
REQUEST_ID: ContextVar[str] = ContextVar("request_id", default="-")

_METRIC_PREFIX = "atlas"


def _route_label(path: str) -> str:
    """Cardinality-bounded route label: at most four path segments."""
    parts = [part for part in path.split("/") if part]
    return "/" + "/".join(parts[:4])


class JsonFormatter(logging.Formatter):
    """One JSON object per log line with consistent fields (ADR 026)."""

    _RESERVED = frozenset(
        {
            "args",
            "asctime",
            "created",
            "exc_info",
            "exc_text",
            "filename",
            "funcName",
            "levelname",
            "levelno",
            "lineno",
            "module",
            "msecs",
            "message",
            "msg",
            "name",
            "pathname",
            "process",
            "processName",
            "relativeCreated",
            "stack_info",
            "thread",
            "threadName",
            "taskName",
        }
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": REQUEST_ID.get(),
        }
        for key, value in record.__dict__.items():
            if key not in self._RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_json_logging(level: int = logging.INFO) -> None:
    """Route the ``atlas`` loggers through the JSON formatter.

    Idempotent: a second call replaces the handler instead of adding
    a duplicate (double-logging is the classic config bug).
    """
    root = logging.getLogger("atlas")
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.propagate = False


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """Count + time every request; log one JSON line with a request id."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        from uuid import uuid4

        request_id = uuid4().hex
        token = REQUEST_ID.set(request_id)
        request.state.request_id = request_id
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            duration_ms = (time.perf_counter() - started) * 1000.0
            route = _route_label(request.url.path)
            registry = metrics()
            registry.counter(
                f"{_METRIC_PREFIX}_http_requests_total", "HTTP requests by route and status."
            ).inc(route=route, method=request.method, status=str(status))
            registry.histogram(
                f"{_METRIC_PREFIX}_http_request_duration_ms", "HTTP request duration in ms."
            ).observe(duration_ms, route=route, method=request.method)
            if status >= 500:
                registry.counter(f"{_METRIC_PREFIX}_http_errors_total", "HTTP 5xx responses.").inc(
                    route=route
                )
            logger.info(
                "http request",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "duration_ms": round(duration_ms, 2),
                },
            )
            REQUEST_ID.reset(token)


def render_metrics(services: object) -> str:
    """Live gauges + the full exposition (authenticated /metrics, ADR 026).

    Every gauge here is read from the real system at scrape time:
    queue depth from the configured queue, index size from the live
    index, worker heartbeats from Redis TTL keys, cache hit rate from
    the cache counters, process CPU and Python heap from the stdlib.
    """
    from atlas.api.services import Services

    assert isinstance(services, Services)
    registry = metrics()

    queue = services.queue
    if queue is not None:
        stats = queue.stats()
        depth = registry.gauge(f"{_METRIC_PREFIX}_queue_depth", "Jobs per status in the queue.")
        depth.set(stats.queued, status="queued")
        depth.set(stats.running, status="running")
        depth.set(stats.failed, status="failed")
        depth.set(stats.dead, status="dead")

    services.index.reload_if_stale()
    index_gauge = registry.gauge(
        f"{_METRIC_PREFIX}_index_documents", "Live documents in the index."
    )
    index_gauge.set(services.index.num_docs)
    segments = registry.gauge(f"{_METRIC_PREFIX}_index_segments", "Segments in the manifest.")
    segments.set(services.index.segment_count)
    version = registry.gauge(f"{_METRIC_PREFIX}_index_manifest_version", "Index manifest version.")
    version.set(services.index.manifest_version)
    disk = registry.gauge(
        f"{_METRIC_PREFIX}_index_disk_bytes", "Index bytes on disk (all segments)."
    )
    disk.set(
        float(sum(path.stat().st_size for path in services.index.segment_paths() if path.exists()))
    )

    cache = services.search_cache
    if cache is not None:
        cache_gauge = registry.gauge(
            f"{_METRIC_PREFIX}_search_cache_entries", "Entries in the in-process search cache."
        )
        cache_gauge.set(float(len(cache)))

    searches = registry.counter(
        f"{_METRIC_PREFIX}_searches_total", "Search requests by method and cache outcome."
    )
    hit_rate = registry.gauge(
        f"{_METRIC_PREFIX}_search_cache_hit_rate", "Share of searches served from the cache."
    )
    pairs = searches.snapshot()
    total = sum(value for _labels, value in pairs)
    hits = sum(value for labels, value in pairs if labels.get("cache_hit") == "true")
    hit_rate.set((hits / total) if total else 0.0)

    from atlas.jobs.redis_queue import RedisQueue

    if isinstance(queue, RedisQueue):
        heartbeats = registry.gauge(
            f"{_METRIC_PREFIX}_worker_heartbeats", "Live worker heartbeat keys."
        )
        live = sum(1 for _key in queue.client.scan_iter(match=f"{queue.prefix}:worker:heartbeat:*"))
        heartbeats.set(float(live))

    cpu = registry.gauge(
        f"{_METRIC_PREFIX}_process_cpu_seconds", "CPU time used by this process (seconds)."
    )
    cpu.set(time.process_time())
    if tracemalloc.is_tracing():
        heap = registry.gauge(
            f"{_METRIC_PREFIX}_process_python_heap_bytes",
            "Python heap allocated by this process (tracemalloc; NOT RSS).",
        )
        heap.set(float(tracemalloc.get_traced_memory()[0]))

    return registry.render()
