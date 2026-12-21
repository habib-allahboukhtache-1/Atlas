# ADR 025: Analytics event model, privacy and retention

- Status: accepted (2026-12-21, Phase 9)

## Context

The control room must show real usage: searches, clicks, crawl and
job activity. That means storing behavioral events - which is a
privacy-sensitive thing to do, and the brief requires an explicit
policy, no IPs or user identifiers, and retention with a purge.

## Decision

### Event model (typed, `src/atlas/analytics/events.py`)

Three event families, each a frozen dataclass validated on
construction:

- **`SearchEvent`**: timestamp, `request_id` (random per request),
  `query_hash` (salted SHA-256 of the normalized query - the default),
  `query_text` (NULL unless `ATLAS_ANALYTICS__STORE_QUERY_TEXT=true`),
  method, filters (domain/date/type/language), `result_count`,
  `latency_ms`, `cache_hit`, `corrected`/`expanded` flags,
  `synthetic` (set only by the load script).
- **`ClickEvent`**: timestamp, `request_id` (joining a search),
  `doc_id`, `rank`, `synthetic`. Recorded only when click tracking
  is enabled (`ATLAS_ANALYTICS__CLICK_TRACKING`).
- **`CrawlEvent`**: timestamp, url hash + domain, status code,
  duration, bytes, outcome (fetched/not_modified/blocked/error).
  Job activity is NOT duplicated - the job system (Phase 8) already
  stores jobs with statuses; dashboards read it directly.

### Privacy policy (docs/privacy.md is normative)

1. **No IP addresses, no user identifiers, no cookies** are stored -
   there is no column for them, and a test asserts the schema has
   none of the forbidden field names.
2. **Query text is hashed by default.** A salt (env
   `ATLAS_ANALYTICS__HASH_SALT`, default generated once into the data
   dir) makes hashes non-comparable across deployments. Raw text is
   stored only when an operator sets the flag - and dashboards then
   show a "query text stored" badge.
3. **Session identity is a random rotating token**: the API issues a
   random 128-bit hex token per request chain (never derived from a
   user), rotates on a configurable interval and is not reversible.
   In v0.4 it exists only to join click -> search.
4. Retention: `ATLAS_ANALYTICS__RETENTION_DAYS` (default 30); the
   purge (`atlas analytics purge`, or automatically on API start)
   deletes events older than the window.

### Storage

PostgreSQL (SQLite in tests), three tables with `(timestamp)` and
composite time-range indexes (`(method, timestamp)` for search,
`(request_id)` for clicks). Alembic migration `0002`. Aggregates are
SQL (`GROUP BY` date buckets), computed on demand - no rollup tables
in v0.4 (300-query dev traffic does not need them; the query shapes
are indexed for range scans).

## Consequences

- Top-query dashboards show hashed prefixes when raw text is off -
  honest, less useful; the "zero-result" list still groups by hash.
- The load script's events are indistinguishable except by the
  `synthetic` flag, which every aggregate endpoint exposes as a
  filter and the UI labels.
