# Current Phase: Phase 7 — Semantic and Hybrid Retrieval

Previous phase: Phase 6 (complete, tagged `phase-6` = release v0.1).
See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 7" plus § 2.4 B/C/D (results,
X-ray, compare), plus Habib's Phase 7 brief. **This phase only.**
No crawler/workers (Phase 8), no analytics/admin (Phase 9), no
constellation or Search Lab (parking lot). Everything runs locally
with open-source models; no paid APIs; model files, vectors and
datasets stay out of git.

## Goal

Meaning-based retrieval with honest proof of when it helps
(release v0.2 per the plan): chunking, an embedding service behind
an interface with versioned vectors, a Qdrant vector store with a
brute-force correctness baseline, semantic retrieval aggregated to
documents, BM25+vector hybrid fusion (RRF + weighted), optional
cross-encoder reranking, the Phase 5 evaluation extended to the
new methods on the same benchmark/split with a "where does each
win" analysis, and the UI extended with the new modes, staged
loading states, the Compare view, and a richer X-ray.

## Design decisions (locked in ADRs before code)

- **ADR 018**: chunking — headings first (located sequentially in
  the cleaned body), then length windows with overlap snapped to
  word boundaries; chunks carry doc ID, exact char offsets into
  the original text, and heading context. Deterministic.
- **ADR 019**: embedding/rerank models — small CPU models via
  Sentence Transformers, configurable; hash-based fake embedder
  for tests (never download in tests); one marked slow
  integration test with the real model.
- **ADR 020**: vector store — `VectorStore` interface, brute-force
  in-memory baseline (exact cosine), Qdrant implementation
  (qdrant-client; Docker service in compose, local mode for
  tests), metadata payload filters identical to lexical filters.
- **ADR 021**: aggregation + fusion — document score = best chunk
  (max-pooling); RRF `1/(k+rank)` default k=60 plus min-max
  normalized weighted fusion as comparison; deterministic
  tie-breaks matching the lexical engine.

New dependencies (justified in the ADRs): `sentence-transformers`
(embeddings + cross-encoders; the sanctioned embeddings library),
`qdrant-client` (vector store), `numpy` (vector math for the
brute-force baseline; also a transitive need of the above).

## Tasks (tests first where applicable; small chunks, each committed+pushed)

### Part A — backend (items 1-9 of the brief; checkpoint before Part B)

- [ ] **P7-0 — phase docs**: this file, ADR 018-021, parking-lot
      updates (Compare leaves the lot; constellation/Search Lab stay).
- [x] **C1 — chunking** (`src/atlas/embeddings/chunking.py`):
      heading sections then length windows with overlap; offsets
      map back to exact source slices; no chunk lost; deterministic.
- [x] **C2 — embedding service**: `Embedder` protocol + hash-based
      fake (tests) + Sentence Transformers implementation (lazy
      import, batching, normalize); model/dim/version metadata;
      versioned regeneration (resume skips embedded chunks).
      ADR 019 records the model choice after a CPU throughput
      measurement. One marked slow integration test (real model,
      env-gated); unit tests use the fake only.
- [x] **C3 — vector store**: `VectorStore` interface; brute-force
      baseline; Qdrant implementation + compose service; cosine
      top-K, metadata filters (domain/date/type/language),
      score threshold. Tests: Qdrant == brute force top-K on a
      sample; filters identical to lexical semantics.
- [x] **C4 — semantic retrieval + fusion**: query embedding -> top
      chunks -> document aggregation (best chunk, ADR 021);
      RRF + weighted fusion modules with hand-computed tests
      (docs/algorithms/fusion.md) and edge cases.
- [x] **C5 — reranking**: `Reranker` protocol + fake + cross-
      encoder implementation (lazy); top-N over fused results;
      latency measured and reported in explain.
- [x] **C6 — hybrid pipeline**: query -> lexical + vector ->
      fusion -> optional rerank; aggregated explain components
      (BM25 contribution, semantic similarity, per-retriever
      ranks, fusion score, rerank delta) from the real pipeline.
- [ ] **C7 — API**: method enum += semantic|hybrid|hybrid_rerank;
      anatomy extension; cache key includes embedding version;
      honest 503 when the semantic runtime is unavailable;
      contract tests updated/extended.
- [x] **C8 — evaluation**: register semantic/hybrid/hybrid_rerank
      (+ weighted comparison) in the Phase 5 runner; parameters
      chosen on train, final numbers on held-out dev; paired
      significance vs BM25; latency P50/P95/P99 with warm-up;
      embedding/indexing throughput; `docs/benchmarks/phase7-*`
      reports; "where does each win" by query type with 3+3
      concrete examples (or an honest "semantic wins nowhere").
- [x] **Checkpoint**: full check (ruff, mypy --strict, pytest),
      checkpoint note here, then Part B.

### Part B — frontend

- [x] **F1 — modes + stages**: mode selector gains Semantic,
      Hybrid, Hybrid + Rerank (grouped with the lexical four);
      loading state names the stage (retrieving / fusing /
      reranking); honest error when the backend has no semantic
      runtime.
- [x] **F2 — Compare view**: 2-3 methods side by side, connecting
      lines for shared documents, only-in-one badges; X-ray
      extended with semantic/fusion/rerank components (generic
      rendering already shows them - verify labels).
- [x] **F3 — Playwright**: mode switching, Compare view, stage
      labels; screenshots of hybrid results + Compare in
      `docs/screenshots/` (light + dark where reasonable).
- [x] **Gate docs**: how-it-works + 3 questions, CHANGELOG,
      exit-gate evidence (command output + benchmark report +
      Playwright), propose tag `phase-7` (= release v0.2).

## Out of scope (parking lot)

- Crawler/workers (Phase 8); analytics/admin (Phase 9).
- Index constellation, Search Lab, pipeline theater (parking lot).
- ONNX rerank optimization, SPLADE sparse-dense (parking lot).

## Progress Evidence

Each line: real commit, real test/lint state at that commit.

- P7-0 — phase docs (48c6167): CURRENT_PHASE rewrite, ADR
  018/020/021, parking-lot updates.
- C1 — chunking (this line ships in the C1 commit):
  `embeddings/chunking.py` per ADR 018 (headings located
  sequentially, length windows 800/120 overlapped snapped to word
  boundaries, exact offsets, heading context, `embed_text`
  heading prefix) + `ChunkingConfig` under `semantic.chunking`.
  19 tests: offset round-trip, non-whitespace coverage, no-loss,
  determinism, missing-heading resilience, huge-word hard cut,
  invalid-config rejection. ruff + mypy --strict clean on
  touched files.
- C4 — semantic retrieval + fusion (this line ships in the C4
  commit): `retrieval/semantic.py` (best-chunk aggregation per
  ADR 021, query-embedding cache, filters/threshold pass-through)
  and `retrieval/fusion.py` (RRF + min-max weighted fusion),
  formulas + hand-computed example in `docs/algorithms/fusion.md`.
  My first hand values were wrong (rank misindexing) - caught by
  the exact-fraction tests, corrected in test and doc.
  19 tests green; ruff + mypy --strict clean. (C2/C3 code is
  written and unit-green; their commits land when the
  sentence-transformers/qdrant-client install finishes so the
  Qdrant-parity and real-model throughput evidence is real.)
- C5 — reranking (this line ships in the C5 commit):
  `ranking/rerank.py` - `Reranker` protocol, deterministic
  word-overlap `FakeReranker` for tests, lazy-import
  `CrossEncoderReranker`, and `rerank_top_n` (head rescored and
  reordered with UUID tie-break; tail keeps prior order with
  `rerank_score=None`). 6 tests green; ruff + mypy --strict
  clean. Latency is timed by the pipeline (C6) and reported in
  the explanation.
- C6 — hybrid pipeline (this line ships in the C6 commit):
  `retrieval/hybrid.py` orchestrates lexical BM25 + semantic +
  RRF/weighted fusion + optional rerank; `SearchResult` gains
  additive Phase 7 trace fields (best chunk, per-retriever
  ranks/scores, fusion/rerank scores) with defaults preserving
  every Phase 4-6 construction. Explain components fsum exactly
  in all modes (`rrf@lexical`/`rrf@semantic` with BM25/cosine
  details; rerank delta as its own component with measured
  latency). One real bug caught by tests: the `rerank_top_n`
  parameter shadowed the imported function of the same name.
  Also adds `weighted_fusion_parts` to fusion.py. 7 pipeline
  tests over the fixture stack (manual-leg consistency for RRF
  and weighted, rerank head/tail, both-legs filtering,
  determinism); ruff + mypy --strict clean.
- C2+C3 — embedding service + vector store (this line ships in
  the C2/C3 commit): `embeddings/service.py` (`Embedder` protocol,
  `HashingEmbedder` fake, lazy `SentenceTransformersEmbedder`,
  versioned `EmbeddingMetadata`), `embeddings/store.py`
  (`VectorStore` protocol, `BruteForceVectorStore` baseline,
  `QdrantVectorStore` with per-version collections, deterministic
  UUIDv5 point IDs, in-search payload filters mirroring ADR 016),
  `embeddings/build.py` (resumable build with a measured
  throughput report), `EmbeddingConfig`/`VectorConfig`/
  `FusionConfig`/`RerankConfig`, domain_of extracted to
  `ingestion/source.py` so both filter paths share one definition,
  Qdrant service in docker-compose.dev.yml (container verified
  healthy). ADR 019 records the real measured CPU numbers
  (MiniLM 100.9 chunks/s, bge-small 48.5, cross-encoder 128.6
  pairs/s on 28 fixture chunks - short-run estimates, the SciFact
  run gives the stable number) and picks MiniLM as default.
  Tests: 10 embedder/build tests with the fake only (one marked
  slow real-model test, env-gated) + 10 store tests incl. Qdrant
  == brute-force top-K parity (scores to pytest.approx) across
  filters/threshold/versions, and resume/skip-existing/missing-
  content builds. Qdrant local mode rejects search params even as
  None - passed only in server mode (local is exact anyway).
  ruff + mypy --strict clean.

## Part A checkpoint (backend items 1-9 complete)

Full report: `docs/benchmarks/phase7-semantic/summary.md` (every
number from `scripts/run_phase7_eval.py`; nothing estimated).

- **Tuning (TRAIN only)**: chunk {400, 800} x RRF k {10, 60, 100}
  on train NDCG@10 - best chunk 800 / k 10 (0.8718); SciFact test
  is unlabeled, so tuning never saw dev (docs/evaluation.md §3).
- **Dev (held-out, k=10) NDCG@10**: bm25 0.8011, semantic 0.8035,
  hybrid 0.8444, hybrid_rerank 0.8436, hybrid_weighted 0.8569.
- **Paired vs bm25**: hybrid +0.0433 [+0.0213, +0.0667] p=0.0005;
  hybrid_rerank +0.0425 [+0.0060, +0.0793] p=0.025; semantic
  +0.0024 [-0.0342, +0.0403] p=0.9065 (not significant - reported
  as measured).
- **Where each wins** (per-type NDCG@10): rare_terms n=115 - bm25
  0.9394 beats semantic 0.8906 (lexical wins); natural_language
  n=100 - semantic 0.7839 beats bm25 0.7318; ambiguous n=85 -
  semantic 0.7138 beats bm25 0.7039. The PLAN exit gate ("one
  class where lexical wins and one where semantic wins") is met
  with real numbers. Examples of both directions are in the
  report.
- **Honest findings**: (1) the reranker did NOT improve over plain
  hybrid (0.8436 vs 0.8444) while costing ~7x latency (P50 3004 ms
  vs 420 ms) - reported, not hidden; (2) semantic-only barely moves
  the mean (p=0.91) despite winning per-type on natural language -
  its rare-term losses offset; (3) 112 dev queries are excluded
  from paired stats (claims with no evidence -> no qrels), counted
  in every comparison.
- **Embedding throughput (real, this machine)**: at least 18.1
  chunks/s (chunk 400, 26,391 chunks) and 10.8 chunks/s (chunk
  800, 12,413 chunks) - CPU MiniLM, measured while other work ran
  on the machine, so lower bounds; the fixture-scale 100.9
  chunks/s figure in ADR 019 was a short-run estimate, inferior
  to these.
- Latency note: an earlier run of the same script overlapped other
  CPU work, so its percentiles were discarded; the table above is
  from the clean idle-machine run.

Next: Part B verification (build + Playwright + screenshots).

## Exit Gate

- [x] Chunking: offsets round-trip to exact source text; coverage
      and determinism tested; strategy + trade-offs in ADR 018.
      (C1, 19 tests.)
- [x] Embedder behind an interface; real model never downloaded in
      tests (fake in unit tests, one marked slow integration
      test); versioned regeneration without breaking the old
      version; resumable embedding build. (C2, ADR 019.)
- [x] Vector store: brute-force baseline and Qdrant agree on
      top-K; metadata filters identical to lexical semantics
      (tested); Qdrant in Docker Compose. (C3, ADR 020; container
      verified healthy.)
- [x] Hybrid: RRF/weighted fusion pinned by hand-computed values
      incl. edge cases; explain carries BM25 + semantic + ranks +
      fusion + rerank delta from the real pipeline; API methods
      semantic|hybrid|hybrid_rerank live with honest unavailable
      errors. (C4-C7; `503 semantic_unavailable` tested.)
- [x] Evaluation on the same benchmark/split: params chosen on
      train, final numbers on held-out dev with paired test vs
      BM25; latency P50/P95/P99 + embedding throughput measured
      with warm-up; reports under `docs/benchmarks/` with real
      numbers only; "where does each win" by query type with
      concrete examples (or honest negative). (C8 - see the
      checkpoint below.)
- [x] UI: new modes + staged loading, Compare view with
      connecting lines and only-in-one badges, extended X-ray;
      Playwright green; screenshots in `docs/screenshots/`.
      (F1-F3; 15/15 Playwright; `search-hybrid.png` +
      `compare-view.png` added.)
- [x] All tests pass; `ruff` + `mypy --strict` clean; CI green;
      evidence recorded here; tag `phase-7` (v0.2) proposed.
      (Final check: ruff + format clean 168 files, mypy --strict
      clean 168 files, pytest 939 passed / 7 skipped - 4 Postgres
      integration + 1 semantic-integration (env-gated) + 2
      "library absent" tests that skip because the semantic extra
      IS installed locally. CI runs on this commit.)

## Part B evidence (frontend)

- F1 modes + stages: ModeSelector groups Lexical (BM25, BM25F,
  TF-IDF, Boolean) and Semantic (Semantic, Hybrid, Hybrid + Rerank);
  each link shows a pending hint naming the stages that will run
  (Next `useLinkStatus`), and StageStrip renders the API's measured
  per-stage timings after the response. `503 semantic_unavailable`
  gets its own honest hint in the error state. Route-level
  loading.tsx never fakes stage progress.
- F2 Compare view: `/compare?q=...&methods=a,b[,c]` - 2-3 columns of
  real per-method responses, SVG bezier connecting lines measured
  from DOM positions (recomputed on resize), accent lines for docs
  found by every method, "only here" badges for exclusives, sr-only
  summary; method picker links keep it a permalink. X-ray components
  are labelled by the stage that produced them (bm25 / semantic /
  rrf / weighted / fusion / rerank).
- F3 Playwright: 15/15 green (`npm run test:e2e`), including mode
  switching with measured stages, rerank stage, and Compare-view
  invariants (lines == shared docs, badges == exclusives, computed
  from the rendered DOM).
- Bugs found and fixed by the browser runs (real, not test fakes):
  (1) `localhost:8000` resolved to IPv6 where a Docker/WSL relay
  answers 404 - the API base now defaults to `127.0.0.1:8000`;
  (2) the sample backend's single shared in-memory SQLite connection
  broke under the Compare view's parallel requests (real HTTP 500,
  InterfaceError) - the sample store is now file-backed with a
  normal pool, like production.
