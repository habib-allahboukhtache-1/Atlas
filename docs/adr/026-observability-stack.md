# ADR 026: Observability stack - homegrown metrics, JSON logs, no OTel

- Status: accepted (2026-12-21, Phase 9)

## Context

The brief asks for Prometheus-style metrics, structured logs and
*optional* OpenTelemetry tracing, and allows adding Prometheus and
Grafana to Docker Compose only if justified - the built-in
dashboards must stand on their own.

## Decision

- **Metrics are ours** (`src/atlas/analytics/metrics.py`): Counter,
  Gauge and Histogram primitives rendered in the Prometheus text
  exposition format at `/metrics`. Histograms use explicit
  millisecond buckets with `_bucket` (cumulative, `le`), `_sum` and
  `_count`; latency percentiles are computed from bucket boundaries
  and clearly labeled as bucket-interpolated approximations, while
  the analytics API computes exact percentiles from stored events
  (the dashboard numbers come from the exact path).
- **No Prometheus/Grafana containers.** The brief's requirement is
  that dashboards stand alone; adding a scraping stack duplicates
  what the control room shows and brings zero numbers of its own.
  The `/metrics` endpoint is scrape-compatible for anyone who wants
  to add them later (parking-lot note).
- **`/metrics` is authenticated** with the same admin tokens as every
  admin route (bearer; viewer is enough for reads) - metrics reveal
  traffic patterns and must not be public.
- **Structured JSON logs**: one Formatter emitting
  `{ts, level, logger, message, request_id?, job_id?, ...extra}`;
  the API middleware stamps a random `request_id` per request and the
  worker stamps `job_id`/`worker_id` (Phase 8 extras ride along).
- **Process CPU** = `time.process_time()` (seconds of CPU - what
  Prometheus' process_cpu_seconds counts); **memory** = Python heap
  from `tracemalloc` labeled `atlas_process_python_heap_bytes`
  (honest: Python allocations only, NOT RSS - labeled as such).
- **OpenTelemetry tracing is PARKED** (`docs/parking-lot.md`): with no
  hosted backend allowed and no OTel collector stack in scope, spans
  would need a local Jaeger/Tempo container and an `opentelemetry`
  dependency for a feature whose data the stage timings already carry
  (`stages` in every semantic search response, job statuses in the
  queue). The brief explicitly allows parking it with a stated
  reason.

## Consequences

- One fewer moving part; every metric number is produced by code
  in this repository, testable with hand-computed exposition output.
- Histogram percentiles from `/metrics` are approximate by nature;
  exact percentiles live in the analytics API over stored events.
