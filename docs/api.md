# ATLAS API reference (`/api/v1`)

The FastAPI app generated this reference's route table; the full
machine-readable contract is committed as **`docs/openapi.json`**
(export: `python -c "from atlas.api import create_app; import json;
print(json.dumps(create_app().openapi(), indent=2))"`), and the
interactive docs live at `/docs` on a running API (ADR 014).

## Conventions

- **Errors**: every non-2xx body is `{"detail": str, "code": str}`
  with stable codes (`invalid_query`, `not_found`,
  `validation_error`, `internal_error`, `semantic_unavailable`,
  `unauthorized`, `forbidden`, `admin_disabled`, `queue_unavailable`,
  `analytics_unavailable`, `rate_limited`).
- **Limits**: query <= 512 chars, `page_size` <= 50,
  `page * page_size` <= 1000 - honest `422`s, never silent clamps.
- **Admin auth**: `Authorization: Bearer <token>` on every
  `/admin` route; the operator token (`ATLAS_API__ADMIN_TOKEN`)
  may write, the viewer token (`ATLAS_API__ADMIN_READ_TOKEN`) may
  only read. No tokens configured -> the admin surface answers 503.
  In public demo mode (`ATLAS_DEMO__MODE=true`, ADR 029) writes answer
  403 `demo_read_only` even with the operator token, and the separate
  `ATLAS_DEMO__ADMIN_TOKEN` grants read-only access.
- **Synthetic traffic**: send `X-Atlas-Synthetic: true` on searches
  (and `synthetic: true` on clicks) to mark load-script events; the
  dashboards label and can filter them.

## Public routes

| route | what it does |
|---|---|
| `GET /health` | liveness (`{"status": "ok"}`) |
| `GET /ready` | readiness: per-dependency state (database with cold-start retry, index, queue, vectors); 503 only when a required one is down |
| `GET /index/stats` | real index numbers: docs, segments, manifest version, per-field aggregates |
| `GET /search` | query the index: `query`, `method` (boolean/tfidf/bm25/bm25f/semantic/hybrid/hybrid_rerank), `page`, `page_size`, `explain`, filters (`domain`, `date_from`, `date_to`, `content_kind`, `language`) |
| `POST /search` | the same as a JSON body |
| `POST /search/click` | record a click joined to a search by `request_id` (stored only when click tracking is on; always 204) |
| `GET /documents/{doc_id}` | metadata + cleaned content (body null when unavailable) |
| `GET /documents/{doc_id}/similar` | lexical look-alikes (BM25 over the document's top terms, `lexical: true`) |
| `GET /suggestions` | spelling corrections a query would get |
| `GET /autocomplete` | prefix completions: vocabulary + popular queries |

A search response carries the **query anatomy** (original, effective,
tokens/stems, phrases, corrections, expansions, embedding model and
version in semantic modes), the true `total`, measured `took_ms`,
per-stage `stages` timings (semantic modes), a `request_id`, and the
results with highlighted snippets and - with `explain=true` - the
score breakdown whose components sum exactly to each score.

## Admin routes (token auth; viewer can read, operator can write)

| route | role | what it does |
|---|---|---|
| `GET /admin/index/status` | viewer | live index identity and size |
| `POST /admin/crawl` | operator | enqueue a crawl (`seed_urls`, `max_pages`) |
| `POST /admin/ingest` | operator | submit one URL |
| `GET /admin/crawl/jobs` | viewer | jobs by status/type + queue stats |
| `POST /admin/crawl/jobs/{job_id}/retry` | operator | re-queue a dead job |
| `POST /admin/crawl/jobs/purge` | operator | delete jobs (all or one status) |
| `POST /admin/crawl/pause` / `resume` | operator | pause/resume claiming |
| `GET /admin/documents` | viewer | document table (status filter) |
| `POST /admin/documents/{doc_id}/recrawl` | operator | re-crawl a document's source |
| `POST /admin/index/merge` | operator | merge all segments (real commit) |
| `POST /admin/index/rebuild` | operator | enqueue a full rebuild job |
| `GET /admin/metrics` | viewer | Prometheus-text metrics (live gauges) |
| `GET /admin/config` | viewer | effective settings, read-only, secrets redacted |
| `GET /admin/analytics/search` | viewer | search aggregates (`from`, `to`, `bucket_seconds`, `include_synthetic`) |
| `GET /admin/analytics/index` | viewer | index analytics (vocabulary, segments, domains) |
| `GET /admin/analytics/crawl` | viewer | crawl aggregates over a window |
| `GET /admin/analytics/health` | viewer | workers, queue depth, error rate, failures |
| `GET /admin/analytics/evaluation` | viewer | report history |
| `GET /admin/analytics/evaluation/diff?a=&b=` | viewer | per-query diff of two reports |
| `POST /admin/analytics/evaluation/run` | operator | enqueue a Search Lab evaluation |
| `GET /admin/analytics/evaluation/reports/{job_id}` | viewer | the lab report (or the job's real status) |
| `GET /admin/analytics/evaluation/lab` | viewer | lab history |

## CORS

Only the configured origins may call the API from a browser
(`ATLAS_API__CORS_ORIGINS`, JSON list; default
`["http://localhost:3000"]`), with `Authorization` and
`Content-Type` headers allowed. Never `*` by default.
