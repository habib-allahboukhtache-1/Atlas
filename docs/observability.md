# Observability: what is measured, where it comes from, how to read it

Phase 9 (ADRs 025–027). Three layers, all real:
**events** (what happened, stored), **metrics** (live counters,
scraped), and the **control room** (aggregates of the first two).

## 1. Events (PostgreSQL, `atlas.analytics`)

Recorded by the API on every successful search (and click when
tracking is on), by the crawler per fetch, and read from the job
system for job activity.

| event | fields (real, per request) | source |
|---|---|---|
| search | timestamp, request_id, query hash (text only with the flag), method, filters, result count, latency, cache hit, corrected/expanded, synthetic | `search_service._finish` |
| click | timestamp, request_id (joins a search), doc id, rank, synthetic | `POST /api/v1/search/click` (opt-in) |
| crawl | timestamp, domain, URL hash, status, duration, bytes, outcome | crawl loop recording |

**Privacy** (`docs/privacy.md`): no IPs, no user identifiers, no
session identity; queries are salted-hashed by default.
**Retention**: `ATLAS_ANALYTICS__RETENTION_DAYS` + `atlas analytics purge`.

## 2. Metrics (`GET /api/v1/admin/metrics`, authenticated)

Prometheus text format from our own registry (`atlas.analytics.metrics`).

| series | type | where it comes from |
|---|---|---|
| `atlas_http_requests_total{route,method,status}` | counter | request middleware |
| `atlas_http_request_duration_ms` | histogram | request middleware |
| `atlas_http_errors_total` | counter | middleware (5xx) |
| `atlas_searches_total{method,cache_hit}` | counter | search path |
| `atlas_search_latency_ms{method}` | histogram | search path |
| `atlas_queue_depth{status}` | gauge | queue.stats() at scrape |
| `atlas_index_documents/segments/manifest_version/disk_bytes` | gauge | live index at scrape |
| `atlas_search_cache_entries`, `atlas_search_cache_hit_rate` | gauge | cache + counters |
| `atlas_worker_heartbeats` | gauge | Redis TTL keys written by workers |
| `atlas_process_cpu_seconds` | gauge | `time.process_time()` |
| `atlas_process_python_heap_bytes` | gauge | `tracemalloc` (Python heap, **not** RSS) |

Histogram percentiles derived from `/metrics` are bucket-interpolated
approximations; the **exact** percentiles are computed from stored
events in the analytics API (that is what the dashboards display).

## 3. Structured logs

`atlas.api.observability.JsonFormatter`: one JSON object per line
with `ts, level, logger, message, request_id` plus extras
(`job_id`, `worker_id`, `method`, `path`, `status`, `duration_ms`).
`request_id` is the SAME random id returned in every search response,
so a UI report can be traced to its log line.

## 4. The control room (how to read each chart)

All under `/admin` (token login, ADR 027); every value is a real
aggregate, empty states say "no data yet".

- **Overview** - health lights (API up, live worker heartbeats,
  error rate since process start, index docs). *Latency by method*:
  exact P50/P95/P99 from events. *Sparkline*: searches per time
  bucket. *Queue depth*: live jobs per status. *Recent failures*:
  dead-lettered jobs with their errors. *Index size*: docs, segments,
  vocabulary, bytes on disk.
- **Search analytics** - volume series, method usage, latency by
  method, top queries, zero-result queries (each **investigate**
  link opens it in the Compare view), cache hit rate, CTR. The
  banner shows whether synthetic traffic is included; queries are
  hashes unless the deployment stores text.
- **Index** - documents, vocabulary, postings, manifest version;
  per-segment table (docs, bytes, age); average field lengths;
  documents per domain; merge/rebuild actions (real endpoints).
- **Crawl management** - processed/success/failures/throughput from
  crawl events, status + domain distributions, live queue stats,
  job feed, pause/resume/purge/retry (real endpoints).
- **Documents** - the metadata store: extraction status filter,
  re-crawl per document.
- **Evaluation history** - every committed report (Phase 5/7 and
  lab runs) with method, split, metrics, commit; pick two to diff
  per query.
- **Search Lab** - run the real evaluation runner with your
  parameters; progress is the job's real queue status, results are
  held-out dev-split metrics with the per-query wins/losses table.
- **Configuration** - the effective typed settings, read-only,
  secrets redacted.

## 5. Load script (`make load`)

Replays benchmark queries at a configurable rate against a running
API. Every event it causes is marked `synthetic: true`
(`X-Atlas-Synthetic` header, click flag). Dashboards label it
"includes synthetic traffic" and can filter it out - synthetic
traffic is never presented as real users.
