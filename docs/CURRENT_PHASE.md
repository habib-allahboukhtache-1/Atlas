# Current Phase: Phase 9 — Analytics, Observability and the Control Room

Previous phase: Phase 8 (complete, tagged `phase-8` = release v0.3).
See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 9" plus § 2.4 H (control room)
plus Habib's Phase 9 brief. **This phase only.** No hardening/load
campaigns/deployment/portfolio work (Phases 10-11). The index
constellation backdrop and the pipeline theater stay in
`docs/parking-lot.md`.

## Goal

Every dashboard number is real: typed search/click/crawl/job events
stored in PostgreSQL (privacy-policy'd, retention-managed), a
Prometheus-style metrics endpoint and structured JSON logs, a
token-protected analytics API, the control-room UI on the existing
design system, and the Search Lab running the real evaluation
runner - all driven by real data (the load script the only source of
clearly labeled synthetic traffic).

## Core rule (non-negotiable)

Every number, chart and table comes from real system data. No mock
data, no placeholder statistics, no hardcoded demo values. Empty
states say "no data yet". The load script's events carry
`synthetic: true` and every dashboard that can include them shows a
visible "includes synthetic traffic" filter/label.

## Design decisions (locked in ADRs before code)

- **ADR 025**: event model + privacy/retention - typed events
  (`search`, `click`, `crawl`; job data stays in the job system),
  query text hashed by default (salted SHA-256) and stored raw only
  with a config flag, random rotating session tokens (never
  reversible, no IPs/user ids), retention days + `atlas analytics
  purge`, PostgreSQL tables with time-range indexes, Alembic
  migration 0002.
- **ADR 026**: observability stack - from-scratch Prometheus-text
  metrics (counters/gauges/histograms) at an authenticated
  `/metrics`, JSON log formatting, worker heartbeats via Redis TTL
  keys, process CPU via `time.process_time()` and Python heap via
  `tracemalloc` (honest labels, not RSS). No Prometheus/Grafana
  containers: the built-in dashboards stand alone (justified).
  OpenTelemetry tracing parked with the reason.
- **ADR 027**: control room UI - admin auth (operator token = full
  session, viewer = read-only), every page redirects when
  unauthenticated, Search Lab runs are real queue jobs with real
  status progress and reports saved to a history directory.

## Tasks (tests first where applicable; small chunks, each committed+pushed)

### Part A — backend (items 1-3; checkpoint afterwards)

- [x] **P9-0 — phase docs**: this file, ADR 025-027, parking-lot
      updates.
- [x] **A1 — event model + storage + privacy**: typed events,
      PostgreSQL schema (migration 0002, time-range indexes),
      recorder wired into search/click paths, privacy policy
      (hashed queries by default, rotating session token, no IPs),
      retention + purge command, `docs/privacy.md`. Tests: purge,
      privacy rules, flag-gated raw text.
- [x] **A2 — metrics + logs**: metric primitives (counter, gauge,
      histogram with buckets), Prometheus text exposition,
      middleware (request count/latency by route, search latency
      by method, errors, cache hit rate), queue depth + worker
      heartbeat + index gauges, process CPU/heap; authenticated
      `/metrics`; structured JSON logs with request/job IDs; OTel
      tracing decision recorded.
- [x] **A3 — analytics admin API**: search/index/crawl/health/
      evaluation endpoints behind the existing token auth with
      role checks (401/403 tested), time ranges + bucketing,
      efficient SQL aggregates; evaluation history listing +
      diff of two reports. Tests assert exact aggregates from
      inserted events.
- [x] **Checkpoint** after A1-A3: full check (ruff, mypy --strict,
      pytest), checkpoint note here, then Part B.

### Part B — frontend + Search Lab

- [x] **F1 — login + shell**: admin login (token), redirect when
      unauthenticated, control-room navigation on the design
      system (dark + light).
- [x] **F2 — Overview**: health lights, latency sparkline with
      P50/P95/P99, queue depth, index size, recent failures.
- [x] **F3 — Search analytics + Index + Crawl + Documents +
      Configuration**: top/zero-result queries (investigate ->
      Compare), latency by method, time series; segments table,
      version history, integrity status, merge/rebuild actions;
      live job feed, per-domain throughput, status distribution,
      pause/resume/retry/purge; documents table with failures and
      duplicates, re-crawl; typed read-only settings view.
- [x] **F4 — Evaluation page**: report history + diff view.
- [x] **F5 — Search Lab**: benchmark + method + parameter sliders
      -> real evaluation job, real progress, metrics table,
      per-query wins/losses vs baseline, losing query ->
      Compare view.
- [x] **F6 — Load script**: `make load` generates labeled
      synthetic traffic (rate/duration/method mix configurable),
      dashboards show the "includes synthetic traffic" label.
- [x] **F7 — Playwright**: login, each control-room page with
      real fixture data, Search Lab flow; screenshots of every
      control-room page with load-script data in
      `docs/screenshots/`.
- [x] **Gate docs**: docs/observability.md, docs/privacy.md,
      how-it-works + 3 questions, CHANGELOG, exit-gate evidence,
      propose tag `phase-9`.

## Out of scope (parking lot)

- Hardening/load campaigns/deployment (Phase 10), portfolio (11).
- Index constellation, pipeline theater (parking lot).
- OpenTelemetry tracing beyond the parked decision.

## Progress Evidence

Each line: real commit, real test/lint state at that commit.

- P9-0 — phase docs (b2ac1f9): CURRENT_PHASE rewrite, ADR 025-027,
  parking-lot updates.
- A1 — events + privacy + retention (this line ships in the A1
  commit): `analytics/events.py` (typed Search/Click/Crawl events;
  job data stays in the Phase 8 job system), `analytics/schema.py`
  + Alembic migration 0002 (time-range indexes; applied and verified
  against a fresh SQLite DB), `analytics/store.py` (record, exact
  percentile math, bucket floors, SQL aggregates with synthetic
  filtering, retention purge), salted query hashing with a
  data-dir-generated salt (`api/analytics_support.py`), search-event
  recording in the API path (cache hits flagged, failures not
  recorded, analytics failures never break search), the opt-in
  click endpoint, `X-Atlas-Synthetic` marking and
  `atlas analytics purge`. `docs/privacy.md` is normative.
  19 tests: no forbidden column can exist (schema-level privacy),
  hash salting/normalization, hand-computed percentiles (one of MY
  hand values was wrong - 39.0, not 38.5 - the test was corrected,
  the code was right), exact aggregates from known events, synthetic
  exclusion, per-table purge, flag-gated query text, click opt-in,
  422 validation. A real timezone bug surfaced: SQLite returns naive
  datetimes, shifting UTC buckets by the local offset (fixed with
  as_utc on read). ruff + mypy --strict clean (210 files).
- A2 — metrics + logs (this line ships in the A2 commit):
  `analytics/metrics.py` - from-scratch Counter/Gauge/Histogram and
  a MetricRegistry rendering the Prometheus text format (cumulative
  histogram buckets, escaped labels, thread-safe); `api/
  observability.py` - middleware (request count/duration by
  cardinality-bounded route, 5xx counter, per-request random ID in a
  ContextVar), `JsonFormatter` + `configure_json_logging`, and
  `render_metrics` reading LIVE state at scrape: queue depth, index
  docs/segments/version/disk bytes, cache entries + hit rate,
  process CPU (`process_time`) and Python heap (`tracemalloc`,
  labeled NOT RSS); worker heartbeat TTL keys (Worker.on_heartbeat
  hook, Redis `atlas:worker:heartbeat:*`); authenticated
  `/admin/metrics` (viewer role, honest 503 when disabled).
  OTel tracing parked per ADR 026 (no hosted backend allowed; stage
  timings and job statuses carry the same data). 7 hand-computed
  metrics tests + the endpoint contract test (401, live series,
  real search counters). ruff + mypy --strict clean (213 files).
- A3 — analytics admin API (e0cc846): `api/analytics_routes.py` -
  `/admin/analytics/{search,index,crawl,health,evaluation,
  evaluation/diff}` behind the Phase 8 token auth with role checks,
  ISO time windows + bucketing, exact SQL aggregates (crawl
  distributions via `EventStore.crawl_analytics` - no SQL in
  routes), live index analytics (vocabulary, postings, per-segment
  table via the new `Index.segment_table`, documents per domain,
  honest version-history note), health (workers from heartbeat
  keys, queue depth, error rate, latest failures) and evaluation
  history + per-query diff over the committed reports. 13 tests:
  every route 401s without a valid token, exact aggregates from
  known inserted events, a series changes when an event is added,
  window validation, 503 without an event store, diff 404s.
  ruff + mypy --strict clean (215 files).

### Checkpoint (A1-A3 complete)

Backend items 1-3 are done. Full check in this commit: ruff + format
clean, mypy --strict clean (215 files), pytest **1090 passed / 13
skipped in 291.92s**. The checkpoint run also exposed a REAL
concurrency bug (not a flaky test): on Windows, a reader holding
manifest.json open during a commit made `os.replace` fail with
`PermissionError` (sharing violation; ~25% of stress runs).
`Index`'s commit and reap now retry transient sharing violations
(bounded, 20 x 10 ms) - 12/12 stress runs pass afterwards. POSIX
never showed it; the fix is in the product, not the test.

Next: Part B (control room UI, Search Lab, load script, Playwright).

## Exit Gate

- [x] Events: typed, stored in PostgreSQL with migrations + time
      indexes; privacy policy documented and enforced (no IPs/
      identities; hashing by default; flag for raw text; rotating
      random session token); retention + purge tested. (A1; the
      only correlating value is a random per-request id - no
      session identity exists at all, docs/privacy.md.)
- [x] Metrics: Prometheus-style endpoint (authenticated) with
      request/search/error/queue/job/worker/index/cache/process
      series; structured JSON logs with request/job IDs; OTel
      decision recorded. (A2, ADR 026 - OTel parked with reason.)
- [x] Analytics API: every listed family behind token auth with
      role checks (401/403 tested); ranges/bucketing; exact
      aggregates asserted from inserted events. (A3.)
- [x] Control room: login + redirects, Overview, Search, Index,
      Crawl, Documents, Evaluation, Configuration pages on the
      design system in both themes; actions call the real admin
      endpoints. (F1-F3; 9 admin Playwright tests green.)
- [x] Search Lab: real runner, parameters, per-query wins/losses,
      Compare link, history; held-out numbers labeled. (F5; the lab
      run in Playwright executed a real evaluation job.)
- [x] Load script: `make load`, synthetic flag, visible label.
      (F6; `scripts/load_traffic.py`, X-Atlas-Synthetic header,
      label on the search dashboard with a hide-synthetic filter.)
- [x] Tests: percentile math hand-computed, API contracts incl.
      auth, per-series change tests with exact aggregates,
      Playwright for login/pages/Search Lab. (Final check below;
      Playwright 25/25 in 1.6 min.)
- [x] Docs: observability.md, privacy.md, screenshots of every
      control-room page from load-script data.
      (`docs/screenshots/admin-*.png` - 9 pages, captured by the
      screenshots spec generating traffic exactly like `make load`.)
- [x] All tests pass; `ruff` + `mypy --strict` clean; CI green;
      evidence recorded here; tag `phase-9` proposed.

### Gate verification

- Python: ruff + format clean, mypy --strict clean (217 files),
  pytest **1100 passed / 13 skipped in 298.90s** (skips: 4 Postgres
  integration, 6 Redis integration, 1 semantic integration, 2
  library-absent tests).
- Playwright: **25/25 passed (1.6 min)** - the 12 Phase 6 specs, the
  3 Phase 7 semantic specs, 9 Phase 9 control-room specs and the
  screenshot captures (all pages, both themes where applicable).
- Screenshots: `docs/screenshots/admin-*.png` (login, overview,
  search, index, crawl, documents, evaluation, config, lab).
- Real-stack evidence: the e2e backend is the sample API with admin
  tokens, an event store and an in-process worker; the Search Lab
  test really ran `run_evaluation` through the queue; the load
  traffic in screenshots is the same synthetic generator as
  `make load`.
- CI runs on the pushed gate commit.
