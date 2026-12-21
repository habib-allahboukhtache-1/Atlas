# ADR 027: Control room UI, admin auth and Search Lab execution

- Status: accepted (2026-12-21, Phase 9)

## Context

The control room (PLAN § 2.4 H) is a multi-page admin UI: overview,
search analytics, index, crawl management, documents, evaluation and
configuration, plus the Search Lab (§ 2.4 F). It must use the same
design system (ADR 017), be token-authenticated, and run real
evaluations - with real progress, never a fake spinner.

## Decision

### Auth

The control room uses the Phase 8 bearer tokens as the session
credential: the login screen stores the token in `sessionStorage`
(not localStorage - it dies with the tab), and every control-room
page is a client component that redirects to `/admin/login` when no
token is present or the server answers 401. Two roles already exist
server-side (operator = `ATLAS_API__ADMIN_TOKEN`, viewer =
`ATLAS_API__ADMIN_READ_TOKEN`); the UI shows write controls only when
the token has the operator role (the API enforces it regardless - the
UI hiding is convenience, never the security boundary).

### Data flow

Every page calls the real admin analytics API through `lib/admin.ts`
(no mock data anywhere; empty states render "no data yet"). Charts
are small hand-built SVG components on the design tokens (sparkline,
bar list, time-series bars) - no charting dependency for what is a
few dozen lines of SVG, and the accent color keeps its
relevance-only meaning.

### Search Lab execution: real jobs, real progress

A lab run is a **real evaluation job on the queue**, not a blocking
request:

1. `POST /api/v1/admin/evaluation/run` validates the parameters
   (method, k1, b, field weights, fusion weight, rerank depth,
   benchmark, split) and enqueues an `eval` job with them;
2. the worker runs `run_evaluation` (the Phase 5 runner) and saves
   the report JSON under `reports/lab/<job_id>.json`;
3. the UI polls the job status (the real queue state: queued ->
   running -> succeeded/failed) and then fetches
   `GET /admin/evaluation/reports/<job_id>` for metrics and the
   per-query wins/losses against the bm25 baseline.

The progress shown is the job's real status, never a fake animation;
a slow run shows "running (real evaluation in progress)" with the
elapsed time. Default benchmark is the committed fixture (fast);
SciFact is selectable and clearly labeled - the split is shown in the
report (dev = held-out numbers).

### Pages

`/admin/login`, `/admin` (overview), `/admin/search`, `/admin/index`,
`/admin/crawl`, `/admin/documents`, `/admin/evaluation`,
`/admin/config`, `/admin/lab`. Shared shell with the control-room
nav; dark and light both first-class.

## Consequences

- The admin UI consumes only `/api/v1/admin/*`; no business logic in
  the frontend.
- Evaluation history = the reports directory + lab reports; the diff
  view compares any two report JSONs by query.
