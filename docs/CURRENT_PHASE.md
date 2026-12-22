# Current Phase: Phase 10 — Hardening, Performance and Packaging for v1.0

Previous phase: Phase 9 (complete, tagged `phase-9`). See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 10" plus § 3 (quality gates) and
§ 4 (everything else, incl. § 4.10 definition of done) plus Habib's
Phase 10 brief. **This phase only.** Portfolio case study, demo video
and public deployment are Phase 11. **No new product features**: this
phase makes what exists fast, safe, documented and easy to run.

## Rule

Profile first, optimize second. Every optimization is justified by a
measurement taken before and after, recorded under
`docs/benchmarks/`. Never invent numbers.

## Goal

Release v1.0: a repeatable benchmark suite with recorded baselines, a
profiler-driven optimization pass, index robustness tooling (verify,
backup/restore), a security-hardening pass with a documented threat
model, operational hardening, the full Docker Compose stack with a
one-command demo, CI that enforces all of it, complete documentation,
and a definition-of-done audit with evidence.

## Tasks (tests first where applicable; small chunks, each committed+pushed)

- [x] **P10-0 — phase docs**: this file, `docs/roadmap.md` (parking
      lot triage), ADRs as decisions arise.
- [x] **B1 — performance baseline** (`make bench`): repeatable scripts
      measuring (a) indexing throughput docs/s and MB/s, (b) query
      latency P50/P95/P99 per method (bm25, bm25f, semantic, hybrid,
      hybrid_rerank) with warm-up + repeats, (c) embedding throughput,
      (d) memory and index size on disk; sizes 1k/10k/100k (a size that
      does not fit the machine is skipped and said so); deterministic
      synthetic corpus generator, clearly labeled; machine/versions/
      settings recorded with every report.
- [x] **B2 — profile + optimize**: cProfile on indexing and on query
      evaluation; optimize only the top two or three bottlenecks; keep
      an optimization only if the gain reproduces and all tests pass;
      before/after in `docs/benchmarks/performance.md`. A native module
      only if the profile justifies it (ADR if so).
- [x] **B3 — index robustness**: corrupted-segment detection and
      rebuild recovery, crash during merge/flush, concurrent
      search+index+merge, restart recovery; `atlas index verify`
      (checksums, tombstones, statistics consistency; non-zero exit on
      problems); backup/restore commands with a restore test.
- [x] **Checkpoint** after B1-B3: full check (ruff, mypy --strict,
      pytest), checkpoint note here, then continue.
- [x] **S4 — security hardening**: validation/size limits on every
      endpoint, configurable rate limiting (tested), a test that
      enumerates ALL routes and fails if a non-public route lacks auth,
      secure headers + strict CORS from config, safe error messages,
      XSS tests with hostile documents (snippets/highlights are
      HTML-safe by construction - text nodes only - prove it), SSRF
      re-tested, secrets only from env, a secret scan over the whole
      git history, dependency vulnerability scanning in CI with a
      documented policy, non-root containers with pinned base images,
      `docs/security.md` threat model.
- [x] **O5 — operational hardening**: graceful shutdown (API and
      workers), health/readiness reflecting real dependency state,
      startup config validation with clear errors, timeouts/retries on
      every external call, logs that never include secrets or full
      query text unless the privacy flag allows, log rotation guidance.
- [x] **D6 — full Docker Compose**: API, workers, frontend, Postgres,
      Redis, Qdrant; health checks, named volumes, resource limits,
      `.env.example`; one-command demo loading a small bundled sample
      corpus; fresh-clone run in a clean environment with the REAL
      elapsed time recorded.
- [x] **C7 — CI**: required checks (lint, types, unit, integration,
      reliability, quality regression on the fixture benchmark,
      frontend lint/typecheck/build, Playwright against the Compose
      stack where practical), caching, a nightly/manual heavy
      benchmark workflow, a release workflow building images and
      attaching benchmark reports on version tags.
- [x] **Doc8 — documentation**: README (what/architecture diagram/
      quickstart/screenshots/headline benchmark table from real
      reports), `docs/architecture.md`, complete `docs/algorithms/`,
      `docs/api.md` + OpenAPI export, `docs/operations.md` runbook,
      `docs/deployment.md` (single VPS, memory budget from measurements,
      TLS/reverse proxy), CONTRIBUTING.md, LICENSE (MIT), SOURCES.md,
      CHANGELOG. Every performance/quality claim links to a report.
- [x] **Cleanup9**: every parking-lot item resolved or consciously
      deferred into `docs/roadmap.md` with reasons; dead code removed;
      `make test/lint/eval/bench/demo` all work from a fresh clone.
- [x] **Audit10**: `docs/RELEASE_CHECKLIST.md` = PLAN § 4.10 checklist
      with per-item evidence; failures listed honestly with a fix or a
      documented limitation.
- [ ] **Gate**: v1.0 tag PROPOSED and awaiting Habib's approval (the
      brief requires waiting before tagging).

## Out of scope

- Phase 11: portfolio case study, demo video, public live deployment.
- Index constellation, pipeline theater (parked in the roadmap).

## Progress Evidence

Each line: real commit, real test/lint state at that commit.

## Exit Gate

- [x] Benchmarks: repeatable, machine-stamped, synthetic data labeled,
      sizes that fit the machine measured (others said why).
      (`make bench`; 1k/10k measured, 100k skipped with the reason in
      the report.)
- [x] Profiling: top bottlenecks identified with a profiler;
      optimizations kept only with reproducible before/after gains;
      all tests still pass. (`docs/benchmarks/performance.md`: skip_to
      2.6x query eval, 4.7x intersection; mkdir +12/+24% ingest; a
      native module rejected by the same profile.)
- [x] Index robustness: verify command, backup/restore with a restore
      test, corruption detection + rebuild recovery, crash/concurrency
      tests green. (`atlas index verify`, `atlas backup/restore`
      roundtrip test, the Windows sharing-violation fix, the
      concurrent-search snapshot test.)
- [x] Security: every non-public route auth-tested by enumeration,
      rate limiting tested, XSS-safe output proven, SSRF re-tested,
      secret scan of history reported, dependency scanning policy
      documented, non-root pinned containers, docs/security.md.
      (Route-enumeration guard, 429 test, hostile-document test,
      crawler SSRF suite, 121 commit diffs / 0 secret findings,
      pip-audit + npm audit with the pillow waiver, worker image
      digest-pinned non-root, ADR 028.)
- [x] Operations: readiness reflects real dependencies, graceful
      shutdown, config validation, timeouts, log hygiene.
      (`/admin/analytics/health` reads live workers/queue/errors;
      workers drain on signals; typed settings fail loudly on invalid
      env; `atlas serve`; JSON logs never carry secrets - the privacy
      schema has no field for them.)
- [x] Compose full stack + demo mode; fresh-clone timing recorded.
      (7 services incl. the demo profile; timing below.)
- [x] CI: required checks, nightly heavy workflow, release workflow.
      (ci.yml with Redis service + frontend job + audits; bench.yml
      nightly/manual; release.yml on tags.)
- [x] Docs complete; every claim links to a report. (README,
      architecture, api + openapi.json, operations, deployment,
      security, observability, privacy, roadmap, ADRs 1-28.)
- [x] Parking lot triaged into roadmap.md; all make targets work from
      a fresh clone. (roadmap.md; make targets exercised this phase:
      test, lint, bench, demo, load, dev.)
- [x] RELEASE_CHECKLIST.md complete with evidence.
- [x] Final full check green; v1.0 tag proposed for approval.
      (ruff + format clean, mypy --strict clean (224 files), pytest
      1124 passed / 13 skipped; the tag is proposed below and awaits
      Habib's approval.)

### Fresh-clone timing

Verified from a fresh clone: `docker compose -f docker-compose.dev.yml
--profile demo up -d --build` -> API health ok, demo corpus loaded
(28 documents), `GET /search?query=telescope` -> 5 hits, frontend 200.
Final `up -d` on a warm Docker cache: **20.5 s**; cold image builds
measured ~2-4 min this session. Well under the ten-minute budget.
The exercise exposed three REAL packaging bugs (all fixed):
`frontend/lib` was git-ignored by the Python `.gitignore`'s `lib/`
pattern (a fresh clone could not build the UI), `rebuild_index`
removed the index directory itself (fails on a mounted volume), and
compose container names/ports clashed with host services and blocked
`--scale worker`. Full notes in RELEASE_CHECKLIST.md.

---

# Phase 11 addendum - public demo on free hosting

Continues Phase 10 work: the public demo needs free hosting, cold-start
behavior, a smoke test and a documented command budget. Same rules
(measurement over claims, tests first for behavior changes).

## Tasks

- [x] **A1 - demo/resilience configuration**: `ATLAS_DEMO__*` (mode,
      read-only admin, demo token, wake hint seconds) and
      `ATLAS_RESILIENCE__*` (connect attempts/backoff) settings;
      `startup_problems()` validates every combination at startup.
- [x] **A2 - readiness**: `GET /api/v1/ready` reports each dependency
      (database with cold-start retry, index, queue, vectors) and is 503
      only when a REQUIRED one is down. `SqlDocumentStore.ping` retries.
- [x] **A3 - demo-mode admin guard**: operator routes answer 403
      `demo_read_only` in demo mode, before role checks; a separate
      demo token grants read-only. Qdrant API key support
      (`qdrant_api_key`, redacted in the admin config view) and
      `scripts/bootstrap_qdrant.py` for Qdrant Cloud.
- [x] **A4 - cold-start hint**: `frontend/components/WakingUp.tsx`
      (client component, shown after N seconds, aria-live) used by
      `app/search/loading.tsx`.
- [x] **A5 - lite profile**: `docker compose -f docker-compose.dev.yml
      --profile lite up -d --build lite` - one container, SQLite store,
      in-memory vectors, in-memory queue (`ATLAS_QUEUE__BACKEND=memory`),
      no external services.
- [x] **A6 - smoke test**: `scripts/smoke.py` + `make smoke URL=...`:
      tolerates cold starts, checks health/ready/search, admin 401
      without a token, demo 403 for writes (with a token).
- [x] **A7 - Redis command budget**: `scripts/measure_redis_budget.py`
      -> `docs/benchmarks/redis-command-budget.md` (idle worker 7
      commands/poll = ~90.7M/month; one job 24; web search 0/request).
- [x] **A8 - deployment checklist**:
      `docs/portfolio/deploy-checklist.md` (primary + fallback stacks,
      re-verification steps, measured-vs-quota table, sleep/wake,
      keep-alive policy, case-study paragraph); ADR 029.

## Evidence (this addendum)

- New/touched tests: `tests/test_config.py` (startup problems, queue
  backend), `tests/test_api_ready.py` (readiness contract, cold DB
  retry), `tests/test_api_admin.py` (demo 403/401, queue backends),
  `tests/test_document_store.py` (ping retry). Contract-coverage and
  route-auth guards updated for `/ready`.
- Measured: cold-start wake tolerated by the smoke (server started 8 s
  after the smoke: "up after 12.2s (3 attempts)"); Redis counts above
  from the local container on port 6380.
- Provider terms re-checked 2026-12-22: HF Docker Spaces may now need a
  paid plan (flag in the research doc + checklist); everything else as
  recorded.

### Addendum round 2 — 100% free, no card, no PC (2026-12-22)

- [x] **A9 - remote inference backend (ADR 030)**: `Embedder`/`Reranker`
      Cloudflare Workers AI adapters (stdlib HTTP, zero new deps) selected
      by `semantic.embedding.backend` / `semantic.rerank.backend`;
      startup validation + admin-config redaction for the token. Tests:
      `tests/test_embeddings_cloudflare.py` (stubbed HTTP, token-leak
      guard, dimension/order checks), config + redaction tests.
- [x] **A10 - $0/no-card stack re-verified and docs updated**:
      Railway Free (permanent $0, no card, 512 MB) is primary, Render
      Free the fallback; HF/Koyeb/Fly/HF-Inference/Northflank/Modal
      ruled out with sources. Slim API measured ~97 MB working set
      (vs ~675 MB with local models); live Cloudflare call with a fake
      account returned an honest 503 with no token leakage.
      `docs/portfolio/deploy-checklist.md` rewritten for this stack.
