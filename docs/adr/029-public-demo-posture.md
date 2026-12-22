# ADR 029: Public demo posture (read-only demo mode, readiness, cold starts)

- Status: accepted (2026-12-22, Phase 11 addendum)

## Context

The Phase 11 brief adds a public, stranger-accessible demo on free
hosting. Three facts shape it:

1. Free managed services **scale to zero** (Neon suspends after 5 idle
   minutes; free Spaces sleep when unused). The first request after a
   nap is slow, and a naive readiness check reports a false failure.
2. A public admin surface with real write tokens is an invitation to
   wipe or refill the demo index. But a read-only control room is a
   legitimate part of the portfolio demo.
3. The Upstash free tier is 500K Redis commands/month. A measurement
   (`docs/benchmarks/redis-command-budget.md`) shows one idle worker
   poll costs 7 commands, ~90.7M/month at the shipped 0.2 s poll - the
   free budget lasts ~4 hours.

## Decision

- **Demo mode is a setting, not a fork** (`ATLAS_DEMO__MODE`,
  `demo.admin_readonly`, `demo.admin_token`). In demo mode every
  operator-class route answers `403 demo_read_only` *before* role
  checks, even for the real operator token; reads stay open; public
  search is untouched. A separate demo token grants only the viewer
  role, so the control room can be shown on synthetic data without
  handing out write access.
- **`GET /api/v1/ready` is the orchestrator probe**: 200 only when the
  document store and index are usable, per-dependency detail (and the
  real error string) otherwise. Optional dependencies (queue,
  vectors) are reported but never fail readiness - the deployment
  makes them optional by configuration.
- **Cold starts are retried, not hidden**: `resilience.connect_attempts`
  / `_backoff_seconds` drive a bounded retry around the database ping
  (`SqlDocumentStore.ping`). The frontend shows a "waking up" hint only
  after `demo.wake_message_after_seconds` (default 8 s), so a fast
  search never flashes an excuse.
- **Configuration is validated once at startup**
  (`AtlasSettings.startup_problems`): every invalid combination is
  listed with its reason instead of failing later at random.
- **The API queue is a backend choice** (`queue.backend`:
  `none` / `memory` / `redis`): `memory` gives the lite profile an
  in-process queue with no external services; `redis` lets the API
  enqueue where workers claim; `none` keeps the job routes an honest
  503. Injected queues still win (tests).
- **The lite profile is a first-class deployment**: one container,
  SQLite store, in-memory vectors, in-memory queue. Fewer features
  (no cross-process workers), full search - the exact stack the test
  suite runs.
- **No persistent worker on the free tier.** The command budget says
  it cannot fit; jobs run on demand or not at all.

## Consequences

- The public Space needs only the demo token (plus the optional
  read-only one); no operator secret lives on a public host.
- Readiness and cold-start behavior are testable without a cloud
  account: the retry loop is unit-tested with a simulated cold DB.
- A deployment that wants workers sets `queue.backend=redis`; the
  measurement, not hope, decides whether its Redis plan can afford
  them.
- The deployment checklist (`docs/portfolio/deploy-checklist.md`)
  carries the provider-specific steps and the measured-vs-quota
  table.
