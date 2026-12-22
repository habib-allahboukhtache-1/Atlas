# Changelog

All notable changes to ATLAS. Every phase ends with an entry.

## [Unreleased] - Phase 10: Hardening, Performance and Packaging (v1.0)

### Added
- Benchmark harness (`make bench`, `scripts/benchmark.py`): repeatable,
  machine-stamped measurements of indexing throughput, per-method query
  latency percentiles, embedding throughput, memory and index size at
  several corpus sizes; deterministic synthetic corpus generator
  (`atlas.evaluation.synthetic`) for sizes real data cannot reach.
- Profiling tool (`scripts/profile_hotspots.py`) and the optimization
  pass it drove (see Fixed).
- Index maintenance (`atlas.indexing.maintenance`): `atlas index verify`
  (checksums + statistics consistency, non-zero exit on problems),
  `atlas backup` / `atlas restore` (index + content + metadata rows,
  restore ends verified).
- Security hardening: configurable sliding-window rate limiting
  (ADR 028), secure headers, a route-enumeration auth test, full-history
  secret scanner (`scripts/scan_secrets.py`), dependency audits in CI
  with a documented waiver policy, `docs/security.md` threat model.
- `atlas serve` CLI and the full Docker Compose stack (API, frontend,
  worker, PostgreSQL, Redis, Qdrant) with a demo profile that loads the
  bundled sample corpus; frontend Dockerfile (non-root).
- CI: Redis service (job-queue integration tests now run), frontend
  typecheck/build/audit job, nightly benchmark workflow, tag-triggered
  release workflow attaching benchmark reports.
- Documentation for v1.0: README rewrite, `docs/architecture.md`,
  `docs/api.md` + `docs/openapi.json`, `docs/operations.md`,
  `docs/deployment.md` (measured memory budget), `docs/roadmap.md`
  (parking-lot triage), `docs/RELEASE_CHECKLIST.md` (PLAN 4.10 audit),
  CONTRIBUTING.md, LICENSE (MIT).

### Fixed
- Postings-cursor `skip_to` re-decoded already-decoded entries on every
  call (79% of query time): forward seeks now continue monotonically.
  Query evaluation 2.6x faster, BM25 P50 at 10k docs 147.6 -> 48.2 ms.
- Content store created existing directories per write: ingest
  throughput +12%/+24%.
- Windows: a concurrent reader could make an index commit fail with a
  sharing violation (`os.replace`); manifest replace and segment reaping
  now retry transiently.
- Compose `container_name` entries prevented `--scale worker`.
- CORS refused the Authorization header (Phase 9 gate, found by the
  control-room e2e).

## [Unreleased] - Phase 9: Analytics, Observability and the Control Room

### Added
- Analytics events (`src/atlas/analytics/`, ADR 025): typed search,
  click and crawl events; PostgreSQL tables (Alembic 0002) with
  time-range indexes; privacy by schema (no IPs, user ids or session
  identity - the only correlating value is a random per-request id);
  salted query hashing by default with an explicit raw-text flag;
  retention setting + `atlas analytics purge`; `docs/privacy.md`.
- Metrics (ADR 026): from-scratch Counter/Gauge/Histogram with
  Prometheus text exposition, an authenticated `/admin/metrics`
  endpoint serving live gauges (queue depth, index size/version/disk,
  cache hit rate, worker heartbeats, process CPU, Python heap),
  request/search/latency/error series, and JSON structured logs with
  request ids. OpenTelemetry tracing parked with the reason.
- Analytics admin API (ADR 025): search/index/crawl/health and
  evaluation-history + diff endpoints behind token auth with roles,
  time windows and bucketing, exact SQL aggregates.
- Control room UI (ADR 027): token login (sessionStorage), Overview,
  Search analytics (with zero-result -> Compare investigate links),
  Index (segments, actions), Crawl management (job feed, controls),
  Documents (status filter, re-crawl), Evaluation history + diff,
  Configuration (read-only, redacted), all on the design system in
  both themes.
- Search Lab: real evaluation runs as queue jobs with real status
  progress, parameter sliders, per-query wins/losses linking into the
  Compare view, saved report history.
- Load script (`make load`): configurable-rate synthetic traffic
  with the visible synthetic label everywhere.
- Additional admin endpoints: documents listing, re-crawl,
  index merge/rebuild, crawl pause/resume, job retry/purge, config.
- Queue pause support in both queue implementations.

### Fixed
- CORS did not allow the `Authorization` header - every browser admin
  call failed its preflight (found by the control-room e2e).
- SQLite returns naive datetimes: analytics buckets shifted by the
  local UTC offset (now normalized with as_utc).
- Windows: a concurrent reader holding the manifest open made a
  commit fail with PermissionError (sharing violation); manifest
  replace and segment reaping now retry transiently.

## [Unreleased] - Phase 8: Crawler, Background Workers, Incremental Indexing

### Added
- In-house job system (`src/atlas/jobs/`, ADR 022): `Queue`
  interface with in-memory (reference) and Redis implementations
  (atomic Lua claim), at-least-once delivery stated honestly with
  mandatory idempotent handlers, visibility timeouts + reaper,
  exponential backoff with jitter, dead-letter queue, idempotency
  keys, priority/FIFO ordering, per-type concurrency.
- Worker loop (`Worker`): thread pool, per-type limits, claim
  heartbeats, graceful drain on stop, structured logs with
  job/worker IDs; `atlas worker` CLI with typed `QueueSettings`.
- Crawler (`src/atlas/crawler/`, ADR 023): URL canonicalization,
  empty-by-default allowlist, per-hop SSRF checks on resolved
  addresses (redirects re-checked), robots.txt (groups,
  longest-match, crawl-delay) cached per host, per-origin politeness
  on every request, sitemaps (incl. indexes, gzip), manual redirect
  handling with limits, size/content-type caps, conditional
  requests, persistent priority frontier, per-URL crawl history,
  resumable crawls.
- Fake web server for tests (`tests/fakeweb.py` + committed
  fixtures): pages, robots with crawl-delay, sitemap index,
  redirects, 404/500, slow, oversized, binary, duplicates, request
  timestamps. Tests never touch a real website.
- Pipeline as jobs (`src/atlas/pipeline/`, ADR 024):
  crawl -> extract -> dedupe -> embed -> index (+ submit_url,
  bulk_import), each idempotent; `IngestionPipeline.ingest_bytes`
  for fetched content.
- Near-duplicate detection (`src/atlas/analysis/minhash.py`):
  from-scratch shingling, Mersenne-prime MinHash, banded LSH; a
  persistent duplicate registry stops near-duplicate pages.
- Incremental indexing (`src/atlas/indexing/incremental.py`,
  ADR 024): content-hash skip, delete + re-add, tombstones,
  `Index.apply_changes` (one manifest write per batch) and
  `Index.reload_if_stale` (per-request visibility).
- Admin API (token auth, operator/viewer roles, closed by default)
  and CLI: `atlas crawl`, `atlas jobs list/retry/purge`.
- Docker Compose: Redis service, worker service (Dockerfile),
  scaling via `--scale worker`; `make demo` crawls the bundled fake
  site end to end.
- Reliability tests: kill mid-job, resume crawl, restart-all,
  ack-after-commit window, poison -> dead letter, backoff windows,
  concurrent-search consistency.
- Measurements (`docs/benchmarks/phase8-reliability.md`): crawl
  21.4 req/s (fake site), indexing 609.8 docs/s, embedding
  26.9 chunks/s, reaper recovery 6.8 ms (+ the 300 s visibility
  floor).

### Fixed
- Politeness originally bypassed by redirect hops, robots and sitemap
  fetches - moved into the fetcher (every request throttled).
- Relative sitemap `<loc>` entries were not resolved against the
  sitemap URL.
- Redirect targets were delivered twice (final-URL delivery dedupe).
- A document could be flagged as its own near-duplicate from stale LSH
  bands; non-strict base64 silently accepted garbage.
- Redis queue: zadd argument order, Lua scan re-popping unwanted jobs,
  positional Lua args, bytes/str replies.

## [Unreleased] - Phase 7: Semantic and Hybrid Retrieval

### Added
- Chunking (`src/atlas/embeddings/chunking.py`, ADR 018): headings
  first (located sequentially, missing headings skipped safely),
  then 800-char windows with 120-char overlap snapped to word
  boundaries; exact source offsets, heading context, deterministic
  chunk IDs. 19 tests pin offsets, coverage, determinism.
- Embedding service (ADR 019): `Embedder` protocol with versioned
  metadata (model, dim, version), a hashing fake for tests (models
  never download in tests), and a lazy Sentence Transformers
  implementation (semantic extra, batched, CPU). Real measured CPU
  throughput recorded in ADR 019 and the Phase 7 report.
- Vector store (ADR 020): `VectorStore` protocol, exact
  brute-force baseline, and Qdrant (per-version collections,
  deterministic point IDs, in-search metadata filters identical to
  the lexical ones, thresholds); Qdrant service in
  docker-compose.dev.yml. Parity test pins Qdrant == brute force.
- Resumable embedding builds (`embeddings/build.py`): skips
  existing points, reports chunks/s, survives missing content.
- Semantic retrieval (ADR 021): best-chunk (max-pool) aggregation
  to documents with exact chunk offsets carried to snippets.
- Hybrid fusion (`retrieval/fusion.py`, `docs/algorithms/fusion.md`):
  Reciprocal Rank Fusion (k configurable, default 60) and
  min-max weighted score fusion, with exact-fraction hand values
  and edge cases pinned.
- Cross-encoder reranking (`ranking/rerank.py`): `Reranker`
  protocol, fake for tests, lazy real implementation; top-N over
  fused results with measured latency reported in the explanation.
- Hybrid pipeline (`retrieval/hybrid.py`): lexical + vector legs,
  fusion, optional rerank; explain components (BM25 contribution,
  semantic similarity, per-retriever ranks, fusion score, rerank
  delta) fsum exactly to the displayed score.
- API: methods `semantic | hybrid | hybrid_rerank`; query anatomy
  carries the embedding model/version; measured per-stage timings
  in the response; honest `503 semantic_unavailable`; the search
  cache key includes the embedding version (regeneration invalidates
  it). Lazy semantic runtime built once per app.
- Evaluation (ADR 012 extension): semantic/hybrid/hybrid_rerank/
  hybrid_weighted registered in the Phase 5 runner; query-type
  classifier (`evaluation/query_types.py`); `scripts/run_phase7_eval.py`
  produced `docs/benchmarks/phase7-semantic/` on SciFact with
  train-only tuning and held-out dev numbers - hybrid 0.8444 vs
  bm25 0.8011 NDCG@10 (p = 0.0005), rare-term queries still won by
  lexical, natural-language by semantic, with the reranker honestly
  losing to plain hybrid.
- Frontend: Semantic / Hybrid / Hybrid + Rerank modes with staged
  pending hints and measured stage strips; Compare view (2-3
  methods, connecting lines, "only here" badges); X-ray labels by
  stage; Playwright coverage for mode switching and Compare.
- `semantic` extra (`sentence-transformers`, `qdrant-client`),
  `numpy` as a base dependency; `.env.example` documents semantic
  settings.

### Fixed
- Qdrant local mode rejects `query_points` params even as `None` -
  the exact-search parameter is now sent only in server mode (local
  mode is exact by construction).
- Autocomplete dropdown opening on mount with an initial value
  (B2 regression) - completions now fetch only after real typing.

## [Unreleased] - Phase 6: Search API, Query Processing, UI Skeleton

### Added
- Versioned REST API (`src/atlas/api/`, ADR 014): FastAPI factory
  with dependency-injected services; GET/POST `/api/v1/search`
  (methods boolean|tfidf|bm25|bm25f, filters, pagination, explain),
  document + lexical-similar endpoints, suggestions, autocomplete,
  health, index stats. Typed Pydantic models mirror the OpenAPI
  contract; one `{detail, code}` error shape; hard limits (512-char
  query, page_size <= 50, result window <= 1000) as honest 422s;
  CORS by env, default `http://localhost:3000` only.
- Query processing layer (`src/atlas/query/`, ADR 015): BK-tree
  spelling correction against the index vocabulary, JSON-file
  synonym expansion (stemmed variants OR-joined), term-trie
  autocomplete merged with a bounded popular-query log. Every
  change is reported in the response's query-anatomy object;
  explicit boolean syntax bypasses processing untouched. Each
  stage independently configurable and tested.
- Snippets + highlighting (A4): densest-hit passage from the
  normalized body with exact character ranges for `<mark>`
  rendering, honest truncation flags, `snippet: null` for
  missing/corrupt bodies; dedicated messy-document test set.
- Filters + cache (ADR 016): domain/date/type/language filters
  applied to the candidate set before ranking via an additive
  engine surface (`matched_documents()`, `search(candidates=...)`)
  so totals and scores stay true; LRU ranking-snapshot cache
  (256 entries) keyed by request + index manifest version, hits
  re-rendered from the live store.
- API contract tests for every endpoint plus an OpenAPI-enumeration
  coverage guard (A7) and a latency smoke test recording real
  fixture-scale numbers (search p50 7.04 ms cold / 9.68 ms cache
  hit, autocomplete p50 3.99 ms).
- Frontend (`/frontend`, ADR 017): Next.js (App Router) +
  TypeScript + Tailwind v4, hand-scaffolded with exact-pinned
  deps. Design-token system (graphite dark + paper light, one
  electric-teal accent reserved for relevance, system font
  stacks, 120 ms motion) mapped into Tailwind via `@theme
  inline`; persisted theme toggle. Home (live `/index/stats`
  chips, combobox autocomplete, example queries), Results
  (highlighted cards, score fingerprints, real X-ray explain
  breakdowns, anatomy strip with typo undo + removable
  expansions, mode selector, filters, pagination), Document
  page (metadata, highlighted body, lexical similar docs).
  Keyboard-first (`/`, j/k, Enter, x, Esc, Cmd/Ctrl+K palette),
  skip link, AA token contrast, reduced-motion handling,
  SR-labelled score bars. Consumes only `/api/v1`; no mock data.
- Playwright e2e (B5): 12 Chromium tests over the real stack
  (search, filter, X-ray, document, typo fix, keyboard) plus a
  screenshots spec writing gate PNGs to `docs/screenshots/`
  (home light/dark, results, X-ray, document).
- Dev setup (B6): `make dev` runs sample backend + frontend;
  `make sample-data` builds the persistent fixture stack under
  `data/sample/` (`scripts/sample_api.py --build-only
  --sample-dir`); `.env.example` documents CORS/API-base env.
- Docs: ADRs 014-017, `docs/how-it-works/phase-6-search-api-and-ui.md`
  with review questions, parking-lot updates (constellation,
  Compare, Search Lab, admin stay parked).

### Fixed
- `glass` utility referenced a nonexistent `--atlas-edge` token;
  borders silently fell back to `currentColor` (found in B1).
- Autocomplete dropdown opened on mount with an initial value;
  now fetches only after the user types (B2).
- Playwright webServer could not spawn via a `../` relative
  command under cmd.exe; config now uses absolute quoted paths
  (found at the B5 gate rerun).

## [Unreleased] - Phase 5: Evaluation Framework

### Added
- Benchmark data format (`src/atlas/evaluation/data.py`,
  `docs/evaluation.md`, ADR 012 § 1): typed JSONL records (queries,
  graded qrels, runs) with strict validation, clear errors, and
  round-trip write/read. No TREC XML dependency.
- From-scratch metrics (`src/atlas/evaluation/metrics.py`,
  `docs/algorithms/metrics.md`): P@K (denominator K), R@K, MRR, MAP,
  graded NDCG@K (linear gain, 1/log2(i+1) discount); undefined metrics
  return None and are excluded from macro means with counts; edge cases
  (no-relevant queries, K > results, ties, duplicates) pinned by
  hand-computed tests; TEST-ONLY `ir_measures` cross-check matches all
  five to 1e-9 (ADR 012 § 2).
- Experiment runner (`src/atlas/evaluation/runner.py`): config → report
  with metrics table, per-query breakdown (best/worst), latency
  P50/P95/P99 (warm-up + repeats), failures, and honesty stamps (git
  commit, index version, dataset, machine, timestamp); reproducibility
  test proves same config → identical metrics.
- Retrieval-method registry (`src/atlas/evaluation/methods.py`): the
  Phase 7 seam — semantic/hybrid/rerank methods register by name over
  the Phase 4 `search()` surface without framework changes (stub method
  in tests). Lexical methods adapt natural-language queries (ADR 013):
  analyzer terms, deduplicated, OR-joined.
- Statistics + sweeps (`src/atlas/evaluation/stats.py`,
  `sweep.py`): from-scratch paired bootstrap percentile CI and
  sign-flip permutation p-value (exact enumeration for n ≤ 20, seeded);
  BM25 k1/b grid sweeps with tables + heatmaps (matplotlib in the `eval`
  extra, dynamically imported for strict mypy); train/dev split
  enforced structurally (leakage test).
- SciFact pipeline (ADR 002): tested adapter (`scifact_adapter.py`),
  checksum-verified download (`scripts/download_benchmark.py`, SHA-256
  recorded in `SOURCES.md`, dataset git-ignored), official-release
  loader support (5,183 docs), `make eval` end-to-end baseline.
- CLI: `atlas eval run` / `atlas eval compare` (TOML config via
  `tomllib` + pydantic).
- CI quality gate: committed fixture benchmark fails if BM25 NDCG@10
  drops below the stored floor (`benchmarks/fixture/quality_thresholds.json`,
  measured 0.9477 against floor 0.75); SciFact-scale runs stay manual.
- Baseline report v1 (`docs/benchmarks/phase5-baseline/`, real runs,
  SciFact dev k=10): boolean 0.0033, tfidf 0.7684, bm25 0.8011, bm25f
  0.8011 (ties bm25 by construction — recorded, parked); bm25 beats
  tfidf +0.0326 NDCG@10, 95% CI [+0.0096, +0.0583], p = 0.0075; sweep
  tuned on train only (best cell train 0.8354), held-out dev result
  reported honestly even when it loses (bm25-tuned 0.7955).
- `docs/adr/012` (evaluation framework) + `docs/adr/013` (query
  adaptation); `docs/how-it-works/phase-5-evaluation.md`.
- Tests: +105 over Phase 4 (705 unit total + 4 PostgreSQL integration).

## [Unreleased] — Phase 4: Lexical Retrieval and Ranking

### Added
- Query language (`src/atlas/query/`): from-scratch lexer +
  recursive-descent parser (no external parser lib) for AND/OR/NOT
  (uppercase keywords), implicit AND, parentheses, `field:term`,
  `"exact phrases"` with `~slop`; frozen hashable AST with canonical
  round-trip formatting; malformed queries report named problems with
  source positions (ADR 011 § 5).
- Postings cursors + Boolean evaluator (`src/atlas/retrieval/`):
  skip-pointer intersection over ownership-filtered merge cursors
  (skips proven used by decode counters), OR/NOT over the live set,
  phrase/slop matching with the ADR 010 § 4 order-preserving gap
  deviation cost; stop-word gaps handled via pre-filter positions.
- Ranking (`src/atlas/ranking/`): TF-IDF (ADR 004 sum default, exact
  cosine option over (term, field) vectors), BM25 (ADR 004 verbatim,
  configurable k1/b, field-local df/dl/avgdl, global N, +1 IDF floor),
  BM25F-style field-weighted BM25 with typed `FieldWeights`; every
  score is `math.fsum` of per-(term, field) contributions
  (`docs/algorithms/tfidf.md`, `docs/algorithms/bm25.md`).
- Retrieval surface (`src/atlas/retrieval/engine.py`):
  `search(index, query, method, *, k, config, analyzer, timestamps,
  now, explain)` for `boolean|tfidf|bm25|bm25f`; doc-UUID-ordered
  boolean results; (score desc, doc UUID asc) ranking with heap top-K;
  named configurable signals (title match, phrase bonus, URL match,
  freshness) in a validated typed `RankingConfig`; explanations whose
  components sum *exactly* to the score (ADR 011).
- Stretch: WAND dynamic pruning (`src/atlas/retrieval/wand.py`) for
  conjunctive BM25 — exact upper-bound pivot pruning over the skip
  cursors, proven identical to exhaustive scoring (docs, order,
  bit-identical scores) by tests.
- `docs/adr/010` (scoring formulations) + `docs/adr/011` (retrieval
  interface, signals, determinism rules), with correction notes for the
  ADR 010 cosine example / BM25F property wording and the ADR 011 § 4
  heap-direction fix; `docs/how-it-works/phase-4-retrieval-and-ranking.md`.
- Tests: +206 over Phase 3 (600 unit total + 4 PostgreSQL integration),
  including reference § 5/§ 6 scores to ±0.000001, independent naive
  cross-checks written from `docs/algorithms/*.md` (no external search
  or ranking library anywhere), and seeded-corpus gate properties.

## [Unreleased] — Phase 3: The Index Core

### Added
- `docs/index-format.md`: normative byte-level segment format (header →
  documents → terms → postings → stats, blake2b-256 footer) and
  `docs/adr/008` (one-file segments, UUID-sorted ordinals, delta+VByte,
  position gaps, tombstones, atomic manifest) + `docs/adr/009` (threshold
  merge policy, wipe-then-rebuild).
- VByte + delta codec (`src/atlas/indexing/vint.py`): LSB-group-first
  Lucene-style integers, u32 range, seeded round-trip properties.
- Analyzer position-gap switch (ADR 008): the standard bundle numbers
  positions before stop-word removal; the reference bundle keeps the
  hand-computed convention.
- In-memory builder (`indexing/builder.py`): per-field term → postings
  (doc, tf, positions) with per-field lengths; matches
  `docs/reference-example.md` exactly (postings, tf, df, lengths, avgdl).
- Immutable segments (`indexing/segment.py`): section-based encoder/decoder,
  skip pointer every 128 entries, checksum footer, lazy on-disk postings
  reads, generic record-based encoding for merges. Header flags bit0 adds
  a fixed-width uncompressed baseline for honest measurement.
- Multi-segment index (`indexing/index.py`): manifest with per-commit
  version + blake2b-256 commit_hash, latest-segment-wins shadowing
  (re-adds replace, tombstones hide), `merge_all`, crash-safe commits with
  orphan reaping, `MergePolicy` auto-merge, and the Phase 4 read API
  (`postings`, `document_frequency`, `length`, `terms`, `document_ids`,
  `get_stats`) — all shadow-filtered and UUID-sorted.
- Full rebuild (`indexing/rebuild.py` + `atlas rebuild-index` CLI): wipes
  the index root and re-indexes every extractable document through the
  real pipeline in `segment_max_docs` batches; `DocumentStore.all_documents()`
  added for deterministic iteration.
- Real compression measurements (`scripts/measure_compression.py`):
  delta+VByte vs the uncompressed baseline through the real pipeline —
  docs/ corpus 142,921 B vs 218,575 B (1.53×); seeded 1,000-doc synthetic
  corpus 1,209,949 B vs 3,855,614 B (3.19×); deterministic across runs.
- Tests: +89 over Phase 2 (398 total: 394 unit + 4 PostgreSQL
  integration), including both gate properties over seeded corpora
  (merge == one bulk commit; delete-then-merge removes the document
  everywhere), reload-from-disk == in-memory, corruption and manifest
  tampering caught, and the reference example matched exactly.
- `docs/how-it-works/phase-3-index-core.md`: plain-language summary +
  3 review questions.

## [Unreleased] — Phase 2: Text-Processing Pipeline

### Added
- `docs/adr/007`: tokenizer word policy, analyzer-bundle design, canonical
  Porter semantics, stdlib-only language detection, MinHash/LSH parameters.
- Token model (`src/atlas/analysis/tokens.py`): frozen `Token` (text,
  0-based final-stream position, character offsets) and tuple-backed
  `TokenStream`.
- Composable steps: NFKC normalization, HTML cleaning (reusing the Phase 1
  extractor), conservative boilerplate removal, Unicode tokenizer,
  lowercasing, per-language stop words (hand-rolled en/fr/de/es), sentence
  and heading segmentation, script+function-word language detection.
- From-scratch Porter stemmer (`analysis/stem.py`) behind a `Stemmer`
  protocol: 23,531/23,531 canonical-reference outputs reproduced exactly.
- Analyzer bundles (`analysis/analyzer.py`): named, immutable pipelines;
  `index_analyzer()` and `query_analyzer()` return the same object
  (tested); `reference` bundle equals the monolithic reference analyzer.
- Near-duplicate detection (`analysis/duplicates.py`): 3-token shingles,
  128 blake2b-seeded MinHash permutations, 32×4 LSH banding, exact Jaccard
  verification — deterministic, no external libraries.
- Ingestion wiring: token-stream JSON sidecars (`<doc_id>.tokens.json`)
  written on CREATED/UPDATED; language detection fills `Document.language`.
- Tests: +216 over Phase 1 (309 total: 305 unit + 4 PostgreSQL
  integration), including a 24-string snapshot gate and the reference
  corpus matched exactly.
- `docs/how-it-works/phase-2-text-analysis.md`: plain-language summary +
  3 review questions.

## [Unreleased] — Phase 1: Document Model and Ingestion v1

### Added
- `docs/adr/005`–`006`: metadata storage stack (SQLAlchemy 2.0 Core,
  Alembic, psycopg 3, PostgreSQL 16 via Docker) and parsing strategy
  (stdlib loaders + `pypdf` as the only new dependency).
- Document model (`src/atlas/ingestion/models.py`): typed `Document` with
  deterministic UUIDv5 IDs, content hash, extraction status, timestamps.
- SHA-256 content hashing and an atomic on-disk content store (raw bytes +
  cleaned text/headings keyed by document ID).
- Loaders with one explicit title policy each (ADR 006): Markdown, plain
  text, HTML (stdlib `html.parser`), SciFact JSONL, PDF (`pypdf`).
- `documents` table via SQLAlchemy 2.0 Core + Alembic revision `0001`;
  `docker-compose.dev.yml` for local PostgreSQL; Makefile `db-up`/`migrate`.
- `SqlDocumentStore` with the CREATED/UPDATED/UNCHANGED contract: UNCHANGED
  performs no write at all.
- Ingestion pipeline with per-item statuses and FAILED rows for broken
  files; `atlas ingest <path>` CLI entry point.
- Deterministic sample corpus generator (`scripts/make_sample_corpus.py`)
  and exit-gate tooling (`scripts/db_snapshot.py`).
- Tests: 93 total (89 unit incl. SQLite in-memory store + CLI, 4
  PostgreSQL integration tests marked `integration`, run in CI against a
  service container and locally against Docker).

### Verified
- Phase 1 exit gate: sample corpus (7 documents) imported twice into real
  PostgreSQL 16; second import `unchanged=7` with a byte-identical
  SHA-256 over every database row. Evidence in `docs/CURRENT_PHASE.md`.

## [Unreleased] — Phase 0: Decisions and Foundations

### Added
- `AGENTS.md`: condensed non-negotiable rules and per-phase workflow.
- `docs/CURRENT_PHASE.md`: Phase 0 tracking with exit-gate evidence.
- `docs/parking-lot.md`: deferred ideas from later phases.
- `docs/adr/001`–`004`: core runtime, benchmark corpus, config system,
  exact TF-IDF/BM25 formulas.
- `docs/reference-example.md`: 5-document toy corpus with fully hand-computed
  token streams, positional postings, TF-IDF and BM25 arithmetic.
- `docs/how-it-works/phase-0-foundations.md`: plain-language summary + 3
  review questions.
- Package skeleton `src/atlas/` (13 single-responsibility modules, typed).
- `src/atlas/config.py`: Pydantic settings (BM25, ranking weights, storage,
  evaluation) with `ATLAS_`-prefixed env overrides.
- Tooling: `pyproject.toml` (ruff, mypy strict, pytest), `Makefile`,
  `.github/workflows/ci.yml`.
- Test suite: 20 tests, 100% coverage; reference math pinned at ±1e-6.

### Fixed
- Reference corpus inconsistency: `dog` postings claimed D3 though D3 has no
  `dog` (df corrected to 1; Q2 now matches D2 only under AND semantics).
  Caught by tests; fixed in the document, never in the test.
- `isolated_settings()` now truly ignores environment variables.
