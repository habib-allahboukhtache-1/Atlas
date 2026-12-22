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

- [ ] **P10-0 — phase docs**: this file, `docs/roadmap.md` (parking
      lot triage), ADRs as decisions arise.
- [ ] **B1 — performance baseline** (`make bench`): repeatable scripts
      measuring (a) indexing throughput docs/s and MB/s, (b) query
      latency P50/P95/P99 per method (bm25, bm25f, semantic, hybrid,
      hybrid_rerank) with warm-up + repeats, (c) embedding throughput,
      (d) memory and index size on disk; sizes 1k/10k/100k (a size that
      does not fit the machine is skipped and said so); deterministic
      synthetic corpus generator, clearly labeled; machine/versions/
      settings recorded with every report.
- [ ] **B2 — profile + optimize**: cProfile on indexing and on query
      evaluation; optimize only the top two or three bottlenecks; keep
      an optimization only if the gain reproduces and all tests pass;
      before/after in `docs/benchmarks/performance.md`. A native module
      only if the profile justifies it (ADR if so).
- [ ] **B3 — index robustness**: corrupted-segment detection and
      rebuild recovery, crash during merge/flush, concurrent
      search+index+merge, restart recovery; `atlas index verify`
      (checksums, tombstones, statistics consistency; non-zero exit on
      problems); backup/restore commands with a restore test.
- [ ] **Checkpoint** after B1-B3: full check (ruff, mypy --strict,
      pytest), checkpoint note here, then continue.
- [ ] **S4 — security hardening**: validation/size limits on every
      endpoint, configurable rate limiting (tested), a test that
      enumerates ALL routes and fails if a non-public route lacks auth,
      secure headers + strict CORS from config, safe error messages,
      XSS tests with hostile documents (snippets/highlights are
      HTML-safe by construction - text nodes only - prove it), SSRF
      re-tested, secrets only from env, a secret scan over the whole
      git history, dependency vulnerability scanning in CI with a
      documented policy, non-root containers with pinned base images,
      `docs/security.md` threat model.
- [ ] **O5 — operational hardening**: graceful shutdown (API and
      workers), health/readiness reflecting real dependency state,
      startup config validation with clear errors, timeouts/retries on
      every external call, logs that never include secrets or full
      query text unless the privacy flag allows, log rotation guidance.
- [ ] **D6 — full Docker Compose**: API, workers, frontend, Postgres,
      Redis, Qdrant; health checks, named volumes, resource limits,
      `.env.example`; one-command demo loading a small bundled sample
      corpus; fresh-clone run in a clean environment with the REAL
      elapsed time recorded.
- [ ] **C7 — CI**: required checks (lint, types, unit, integration,
      reliability, quality regression on the fixture benchmark,
      frontend lint/typecheck/build, Playwright against the Compose
      stack where practical), caching, a nightly/manual heavy
      benchmark workflow, a release workflow building images and
      attaching benchmark reports on version tags.
- [ ] **Doc8 — documentation**: README (what/architecture diagram/
      quickstart/screenshots/headline benchmark table from real
      reports), `docs/architecture.md`, complete `docs/algorithms/`,
      `docs/api.md` + OpenAPI export, `docs/operations.md` runbook,
      `docs/deployment.md` (single VPS, memory budget from measurements,
      TLS/reverse proxy), CONTRIBUTING.md, LICENSE (MIT), SOURCES.md,
      CHANGELOG. Every performance/quality claim links to a report.
- [ ] **Cleanup9**: every parking-lot item resolved or consciously
      deferred into `docs/roadmap.md` with reasons; dead code removed;
      `make test/lint/eval/bench/demo` all work from a fresh clone.
- [ ] **Audit10**: `docs/RELEASE_CHECKLIST.md` = PLAN § 4.10 checklist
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

- [ ] Benchmarks: repeatable, machine-stamped, synthetic data labeled,
      sizes that fit the machine measured (others said why).
- [ ] Profiling: top bottlenecks identified with a profiler;
      optimizations kept only with reproducible before/after gains;
      all tests still pass.
- [ ] Index robustness: verify command, backup/restore with a restore
      test, corruption detection + rebuild recovery, crash/concurrency
      tests green.
- [ ] Security: every non-public route auth-tested by enumeration,
      rate limiting tested, XSS-safe output proven, SSRF re-tested,
      secret scan of history reported, dependency scanning policy
      documented, non-root pinned containers, docs/security.md.
- [ ] Operations: readiness reflects real dependencies, graceful
      shutdown, config validation, timeouts, log hygiene.
- [ ] Compose full stack + demo mode; fresh-clone timing recorded.
- [ ] CI: required checks, nightly heavy workflow, release workflow.
- [ ] Docs complete; every claim links to a report.
- [ ] Parking lot triaged into roadmap.md; all make targets work from
      a fresh clone.
- [ ] RELEASE_CHECKLIST.md complete with evidence.
- [ ] Final full check green; v1.0 tag proposed for approval.
