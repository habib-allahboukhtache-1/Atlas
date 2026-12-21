# Current Phase: Phase 8 — Crawler, Background Workers, Incremental Indexing

Previous phase: Phase 7 (complete, tagged `phase-7` = release v0.2).
See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 8" plus Habib's Phase 8 brief.
**This phase only.** No analytics dashboards, admin UI or metrics
endpoints beyond what the workers need (Phase 9). Everything runs
locally; the crawler only ever touches an allowlisted site (the
committed fake web server in tests/dev).

## Goal

Make ATLAS ingest the living web safely and incrementally: a small
in-house job system (queue + worker process) behind an interface, a
polite and SSRF-hardened crawler, the ingestion pipeline expressed as
idempotent job stages (crawl -> extract -> dedupe -> embed -> index),
incremental index updates with a documented visibility rule, and the
reliability evidence that makes it trustworthy (kill a worker, resume
a crawl, restart everything, poison pages - no duplicates, no losses).

## Safety rules for the crawler (non-negotiable, tested)

- Tests/dev crawl ONLY the local fake web server
  (`tests/fixtures/fakeweb/` + `tests/fakeweb.py`): pages, sitemaps,
  robots.txt, redirects, errors, slow responses, duplicates. Never a
  real website in tests or CI.
- robots.txt honored (Disallow + Crawl-delay), per-domain politeness
  and rate limits, configurable User-Agent that includes a contact URL.
- SSRF protection: private/loopback/link-local/reserved addresses
  refused - before connecting, after DNS resolution, and after every
  redirect; non-http(s) schemes refused; oversized responses refused.
  Each case tested (the loopback allowance for the fake server is an
  explicit test-only policy flag, off by default).
- Crawl only allowlisted domains; the default allowlist is EMPTY.

## Design decisions (locked in ADRs before code)

- **ADR 022**: job system - at-least-once delivery (documented
  honestly), idempotent handlers required, visibility timeout for dead
  workers, exponential backoff with jitter, dead-letter queue,
  per-type concurrency limits, graceful shutdown; `Queue` interface
  with Redis and in-memory implementations.
- **ADR 023**: crawler safety - allowlist + SSRF policy enforced per
  hop on resolved addresses, robots.txt (user-agent groups, crawl
  delay) cached per host, per-domain rate limit, conditional requests
  (ETag/Last-Modified), redirect/timeout/size limits, canonical URL
  rules.
- **ADR 024**: incremental indexing - content hash as the change
  detector (unchanged -> skip), changed -> delete + re-add atomically
  per batch, N failed fetches -> tombstone; the visibility rule (a
  search sees a document after the index version that contains it is
  published); the index version advances only after the whole batch
  is committed.

New dependency (justified in ADR 022): `redis` (Python client) for
the Redis-backed queue mandated by the brief; tests use the
in-memory implementation (plus an env-gated real-Redis integration
test through the Docker Compose service).

## Tasks (tests first where applicable; small chunks, each committed+pushed)

### Part W — backend (checkpoint after items 1-3)

- [ ] **W0 — phase docs**: this file, ADR 022-024, parking-lot
      updates.
- [x] **W1 — job system** (`src/atlas/jobs/`): Job model (id, type,
      payload, status queued/running/succeeded/failed/dead, attempts,
      timestamps, idempotency key), `Queue` protocol, `InMemoryQueue`
      and `RedisQueue`, exponential backoff + jitter, dead-letter,
      visibility timeout, concurrency limits, graceful shutdown.
- [x] **W2 — worker process**: `atlas worker` (job types +
      concurrency from settings), structured logs with job/request
      IDs, signal shutdown; two workers on one queue never run the
      same job (tested).
- [x] **W3 — crawler** (`src/atlas/crawler/`): frontier (priority +
      depth), URL canonicalization, duplicate detection, sitemaps
      (incl. indexes), robots cache, fetch with redirect limits,
      retries, timeouts, content-type/size checks, conditional
      requests, crawl history. Fake web server fixtures + SSRF
      tests.
- [x] **Checkpoint** after W1-W3: full check (ruff, mypy --strict,
      pytest), checkpoint note here, then continue.

- [x] **W4 — ingestion integration**: fetched pages through the
      existing pipeline; direct URL submission + bulk import job
      types; fetch metadata stored (status, headers used, duration,
      final URL).
- [x] **W5 — pipeline as jobs**: crawl -> extract -> dedupe (exact
      hash + MinHash near-duplicate) -> embed -> index, each stage a
      job type resuming from its own state; re-running a stage
      never duplicates data.
- [x] **W6 — incremental indexing**: unchanged hash skipped;
      changed -> delete + re-add lexical and vector update; 404/
      removed -> tombstone after N failures; visibility rule
      documented and tested.
- [x] **W7 — index/queue consistency**: index version advances only
      after a batch is fully committed; concurrent searches see a
      consistent snapshot (tested).
- [x] **W8 — reliability tests**: kill worker mid-job (retried, no
      duplicates/losses); interrupted crawl resumes to the same
      index; full restart recovery; repeated ingestion idempotent;
      poison page -> N retries -> dead letter, crawl continues;
      robots/rate-limit timing assertions.
- [x] **W9 — CLI + admin API**: `atlas crawl --seed URL`,
      `atlas jobs list/retry/purge`; admin endpoints
      (POST /api/v1/admin/crawl, POST /api/v1/admin/ingest,
      GET /api/v1/admin/crawl/jobs, GET /api/v1/admin/index/status)
      with token auth + role checks, unauthorized access tested.
- [x] **W10 — Docker Compose**: Redis + worker service, scaling
      documented (`--scale worker=3`), `make demo` runs a small
      crawl against the bundled fake site.
- [x] **W11 — measurements** (`docs/benchmarks/phase8-*`): crawl
      throughput (fake site), indexing throughput, embedding
      throughput, recovery time after a killed worker - real runs,
      machine + settings stated.

## Out of scope (parking lot)

- Analytics dashboards/admin UI/metrics endpoints (Phase 9).
- JS-rendering crawler, distributed queue beyond Redis, politeness
  across multiple domains of real sites (later phases).

## Progress Evidence

Each line: real commit, real test/lint state at that commit.

- P8-0 — phase docs (b854082): CURRENT_PHASE rewrite, ADR 022-024,
  parking-lot updates.
- W1+W2 — job system + worker (this line ships in the W1/W2
  commit): `jobs/models.py` (immutable Job lifecycle),
  `jobs/backoff.py` (exponential, capped, jittered - seeded),
  `jobs/queue.py` (the Queue contract), `jobs/memory.py` (the
  reference implementation), `jobs/redis_queue.py` (atomic Lua
  claim/promote/reap, per-version keys), `jobs/worker.py` (thread
  pool, per-type concurrency, heartbeats, graceful drain,
  structured logs), `jobs/registry.py` (job type -> handler) and
  `atlas worker` in the CLI with `QueueSettings` typed config.
  11 in-memory semantics tests + 6 real-Redis integration tests
  (docker redis on :6380 locally; env-gated `ATLAS_REDIS_URL`) +
  6 worker tests (two workers never run the same job - 30 jobs,
  3 workers, exactly-once execution verified; per-type limits;
  graceful shutdown drains a running job; poison -> dead letter).
  Real bugs the Redis tests caught: redis-py `zadd` argument
  order, Lua scan popping the same unwanted job twice, positional
  vs keyword Lua args, bytes vs str replies. ruff + mypy
  --strict clean.
- W3 — crawler (this line ships in the W3 commit):
  `crawler/urls.py` (canonicalization: case, default ports,
  fragments, tracking params, sorted query, slashes,
  trailing-slash policy), `crawler/policy.py` (CrawlPolicy with
  EMPTY default allowlist, SSRF check over every resolved address
  incl. IPv4-mapped IPv6, contact-URL UA validation),
  `crawler/robots.py` (group precedence, longest-match Allow/
  Disallow, crawl-delay, per-host cache), `crawler/sitemap.py`
  (urlset/index, gzip), `crawler/fetch.py` (manual redirects with
  per-hop SSRF + politeness on EVERY hop incl. robots/sitemaps/
  retries, size cap, content-type check, conditional requests,
  backoff), `crawler/frontier.py` (priority+depth heap, dedupe,
  JSON persistence), `crawler/history.py` (per-URL state,
  atomic JSON), `crawler/crawl.py` (the loop, sitemap seeding,
  redirect delivery dedupe, tombstoning). `tests/fakeweb.py` +
  committed fixtures (pages, robots with crawl-delay, sitemap
  index, redirects, 404/500, slow, oversized, binary,
  duplicates). 62 crawler tests, all against the fake server.
  Real bugs the tests drove out: politeness bypassed by redirect
  hops/robots/sitemaps (moved into the fetcher), relative sitemap
  <loc>s unresolved, redirect targets delivered twice, frontier
  resume needed persistence. Checkpoint full check: ruff clean
  (193 files), mypy --strict clean (193 files), pytest 1018
  passed / 13 skipped (6 Redis integration gated by
  ATLAS_REDIS_URL).
- W6+W7 — incremental indexing + consistency (this line ships in
  the W6/W7 commit): `Index.apply_changes` (deletes + adds in ONE
  manifest write - the batch is the unit of consistency) and
  `Index.reload_if_stale` (per-request freshness for long-lived
  readers, the visibility rule in code); `indexing/incremental.py`
  with the `IndexLedger` (doc -> indexed hash + version, atomic
  JSON), `apply_batch` classifying CREATED/UPDATED/UNCHANGED/
  TOMBSTONED/MISSING, hash-based skip, delete+re-add, tombstone
  cleanup and ledger-after-commit ordering; `VectorStore.
  delete_document` in both implementations for stale vectors.
  8 tests incl. the concurrent-search test: a reader thread
  observing searches during a batch only ever sees the full
  before or the full after snapshot, and exactly one commit per
  batch is asserted by manifest version. ruff + mypy --strict
  clean (195 files).
- W4+W5 — pipeline as jobs + dedupe (this line ships in the
  W4/W5 commit): `IngestionPipeline.ingest_bytes` (fetched bytes
  with a URL canonical source; loader routed by content kind
  through a synthetic suffix path); `pipeline/context.py`
  (PipelineContext with injectable everything) and
  `pipeline/stages.py` registering crawl / extract / dedupe /
  embed / index / submit_url / bulk_import handlers, each
  idempotent and chaining by enqueue with (url, hash) or
  (doc, hash) idempotency keys; `analysis/minhash.py` - from
  scratch shingling, Mersenne-prime universal MinHash and banded
  LSH with `best_near_duplicate`; `DuplicateRegistry` persists
  signatures atomically. `CrawlerSettings` added to typed config
  (empty allowlist default, loopback flag documented test-only).
  9 MinHash tests (hand-computed permutation, seeded Jaccard
  estimate vs true, LSH candidates) + 5 pipeline tests through a
  real Worker: full chain, rerun idempotency (zero new commits),
  kill-mid-job recovery via visibility timeout with no
  duplicates, poison job dead-lettered while the crawl
  continues, and interrupted-crawl resume equalling an
  uninterrupted run. Real bugs caught: the dedupe registry could
  mark a document as its own duplicate from stale bands (fixed in
  BandIndex.add via replace-on-readd) and non-strict base64
  silently accepted garbage (now validate=True). ruff + mypy
  --strict clean (201 files).
- W8+W9+W10+W11 (this line ships in the gate commit):
  `test_reliability.py` (ack-after-commit crash window is a no-op on
  re-delivery; restart-all recovers a running claim via the reaper;
  a retry never runs before its backoff window), admin API
  (`api/admin.py`: 4 routes, bearer tokens from env, operator/
  viewer roles, 401/403/503-closed tested - 7 tests; wired into the
  contract-coverage guard), CLI (`atlas crawl --seed`,
  `atlas jobs list/retry/purge`, `atlas worker` registering the
  pipeline handlers), Dockerfile + compose redis/worker services
  (image builds, compose validates, scaling documented),
  `scripts/demo_crawl.py` as `make demo` (fake site -> pipeline ->
  real searches, verified: 15 jobs, 0 dead, 4 docs), and
  `scripts/measure_phase8.py` -> `docs/benchmarks/phase8-
  reliability.md` with measured numbers.

## Exit Gate

- [x] Job system: at-least-once documented (ADR 022); retries with
      backoff+jitter, dead-letter, visibility timeout, concurrency
      limits, graceful shutdown all tested; Redis + in-memory.
      (11 memory tests + 6 real-Redis integration tests + 6 worker
      tests.)
- [x] Worker: `atlas worker` runs, logs job/request IDs, shuts down
      cleanly on signals; two workers never double-process (tested).
      (30 jobs over 3 workers, exactly-once execution.)
- [x] Crawler: robots (incl. crawl-delay), allowlist, SSRF cases,
      canonicalization, sitemaps, redirects/limits, conditional
      requests - each tested against the fake server only.
      (62 crawler tests; no test ever opens a real site.)
- [x] Pipeline stages as idempotent jobs; re-running never
      duplicates. (5 pipeline e2e tests incl. rerun with ZERO new
      commits.)
- [x] Incremental indexing: hash skip, delete+readd, tombstone,
      visibility rule documented + tested. (ADR 024, 8 tests.)
- [x] Index/queue consistency: version after commit, concurrent
      searches consistent (tested). (Reader thread sees only
      complete before/after snapshots; ack-after-commit pinned.)
- [x] Reliability suite green: kill mid-job, resume crawl,
      restart-all, idempotency, poison -> dead letter, robots/rate
      timing. (test_reliability.py + the pipeline/crawler tests.)
- [x] CLI + token-protected admin API with role checks (unauthorized
      tested). (7 admin tests: 401 missing/wrong, 403 viewer write,
      202 operator, closed-by-default 503.)
- [x] Docker Compose has Redis + worker; scaling documented; `make
      demo` crawls the bundled fake site. (Worker image builds;
      compose validates 4 services; `--scale worker=3` documented in
      the compose header; `make demo` verified end to end.)
- [x] Measurements recorded with real numbers.
      (`docs/benchmarks/phase8-reliability.md`: crawl 21.4 req/s,
      indexing 609.8 docs/s, embedding 26.9 chunks/s, reaper
      recovery 6.8 ms + the 300 s visibility floor.)
- [x] All tests pass; `ruff` + `mypy --strict` clean; CI green;
      evidence recorded here; tag `phase-8` proposed.

### Gate verification

- ruff + format clean; mypy --strict clean (204 files); pytest
  **1050 passed / 13 skipped in 207.79s**; the 13 skips are 4
  Postgres integration, 6 Redis integration (ATLAS_REDIS_URL), 1
  semantic integration, 2 "library absent" tests that skip because
  the extras ARE installed locally.
- Playwright: frontend untouched this phase (15/15 at the Phase 7
  gate; no UI change in Phase 8).
- Real-stack evidence: `make demo` crawled the fake site (15 jobs,
  0 dead, 4 indexed docs, real searches printed); admin API exercised
  through TestClient with a real in-memory queue; job system exercised
  against a real Redis container.
- CI runs on the pushed gate commit.
