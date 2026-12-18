# Current Phase: Phase 5 — Evaluation Framework

Previous phase: Phase 4 (complete, tagged `phase-4`). See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 5: Evaluation framework" plus
Habib's Phase 5 brief. **Evaluation only.** No API, UI, embeddings or
hybrid search (Phases 6 and 7). The framework must be pluggable so
Phase 7 can register semantic, hybrid and rerank methods without
changing it.

## Goal

Measure search quality objectively with our own code: a typed JSONL
benchmark format (queries, graded qrels, runs); from-scratch metrics
(Precision@K, Recall@K, MRR, MAP, NDCG@K with graded relevance)
cross-checked against a trusted library in a TEST-ONLY dependency; an
experiment runner that turns one config file into a full report
(metrics table, per-query breakdown, latency P50/P95/P99, failures,
machine/config/commit/index/dataset/timestamp stamps) with a
reproducibility test; parameter sweeps (BM25 `k1`/`b`, field weights)
with heatmaps and an honest train/dev split; paired significance
testing; a real baseline report (Boolean vs TF-IDF vs BM25 vs BM25F)
under `docs/benchmarks/` via `make eval`; a CI quality-regression gate
on a small committed fixture benchmark; and an `atlas eval run` /
`atlas eval compare` CLI over a method registry.

## Design decisions (locked in ADR 012, committed before code)

- **Benchmark format**: JSONL (three record types: queries, qrels,
  runs) — typed, stdlib `json`, no XML dependency (TREC-style was the
  alternative; recorded in ADR 012 § 1).
- **Metric family** (ADR 012 § 2, formulas in `docs/algorithms/metrics.md`):
  P@K (denominator K), R@K (denominator = qrel-relevant count), MRR
  (binary, first relevant), MAP (binary rel > 0, macro), NDCG@K graded
  (linear gain = rel, discount 1/log2(i+1), IDCG from qrels).
- **Edge cases pinned by tests**: queries with no relevant documents
  (per-query value None, excluded from macro), K > results (P@K uses K),
  score ties (run order decides), duplicate docs in a run (first/best
  rank kept).
- **Cross-check**: `ir_measures` in a TEST-ONLY extra (`crosscheck`);
  `pytrec_eval` cannot build on Python 3.13/Windows (no wheel, C build
  fails) — stated, not hidden. Core metrics stay ours (AGENTS.md rule 1).
- **Significance**: paired bootstrap percentile CI + paired permutation
  test, from scratch, seeded (ADR 012 § 5; no scipy in core).
- **Plots**: `matplotlib` in an `eval` extra — the one justified new
  dependency (plots are explicitly permitted; sweeps need heatmaps).
- **Config files**: TOML via stdlib `tomllib` + pydantic validation
  (no new dependency).
- **Pluggability**: a `RetrievalMethod` registry (name + callable over
  the Phase 4 `search()` surface); Phase 7 registers semantic/hybrid/
  rerank without touching the framework (ADR 012 § 6).
- **Honest tuning**: sweeps tune on train queries only (SciFact: the
  official claims_train/claims_dev split); final numbers are reported on
  held-out dev queries; documented in `docs/evaluation.md`.
- **SciFact** (ADR 002) is the public benchmark: claims/annotations
  CC BY 4.0, corpus abstracts (S2ORC) ODC-By 1.0, code Apache 2.0 —
  verified from the repo LICENSE; download + SHA-256 checksum recorded
  in `SOURCES.md`; datasets stay git-ignored (`data/`).

## Tasks (tests first for every item; small chunks, each committed+pushed)

- [x] **Chunk 0 — phase docs**: this file, ADR 012, `SOURCES.md`
      (SciFact license + URL + checksum, NFCorpus status).
- [x] **Chunk 1 — benchmark data format** (`src/atlas/evaluation/data.py`,
      `docs/evaluation.md`): typed JSONL records (queries, graded qrels,
      runs) with strict validation and clear errors; round-trip
      write/read; the format spec with the train/dev policy.
- [x] **Chunk 2 — metrics** (`src/atlas/evaluation/metrics.py`,
      `docs/algorithms/metrics.md`): P@K, R@K, MRR, MAP, NDCG@K from
      scratch; tiny hand-computed examples with the arithmetic shown in
      test comments; edge cases (no-relevant queries, K > results, ties,
      duplicates); cross-check against `ir_measures` on a sample run
      (TEST-ONLY extra).
- [x] **Chunk 3 — experiment runner** (`src/atlas/evaluation/runner.py`,
      `benchmarks/fixture/`): config file → report (metrics table,
      per-query breakdown with best/worst, latency P50/P95/P99 with
      warm-up + repeated runs, machine + run settings, failures); report
      stores config, git commit, index stamp, dataset, timestamp;
      reproducibility test (same config → identical metrics); committed
      fixture benchmark (few dozen docs + queries) ingested through the
      existing ingestion pipeline and indexed.
- [x] **Chunk 4 — statistics + sweeps** (`src/atlas/evaluation/stats.py`,
      `src/atlas/evaluation/sweep.py`): paired bootstrap CI + permutation
      test between two methods; grid over BM25 `k1`/`b` and field
      weights; tables + heatmap images; train/dev split enforced for
      tuning, final numbers on held-out queries.
- [x] **Chunk 5 — CLI + CI quality gate** (`src/atlas/cli.py`,
      `tests/`): `atlas eval run` and `atlas eval compare`; a committed
      fixture benchmark test that fails if BM25 NDCG@10 drops below a
      stored threshold (threshold from a real run); large dataset runs
      stay manual (`make eval`), not in CI.
- [ ] **Chunk 6 — SciFact end-to-end + baseline report**
      (`scripts/download_benchmark.py`, `docs/benchmarks/`, Makefile):
      download script with SHA-256 verification; ingest SciFact through
      the pipeline and index it; `make eval` regenerates the baseline
      report (Boolean vs TF-IDF vs BM25 vs BM25F) as markdown + JSON;
      sweep on train, report on held-out dev. Real runs only.
- [ ] **Gate docs**: `docs/how-it-works/phase-5-evaluation.md` (plain
      language + 3 questions), CHANGELOG entry, exit-gate evidence with
      real command output, CI green, propose tag `phase-5`.

## Out of scope (parking lot)

- API endpoints, query suggestions, UI → Phase 6.
- Semantic, hybrid, rerank methods, embeddings → Phase 7 (the registry
  seam is built here; the methods are not).
- Learning curves, significance beyond paired tests, effect-size
  reporting → parking lot (`docs/parking-lot.md`).

## Progress Evidence

Each line: real commit, real test/lint state at that commit.

- **Chunk 0** (`35b546f`): phase docs, ADR 012, SOURCES.md SciFact
  license/URL/SHA-256 (tarball downloaded + verified 2026-12-18).
- **Chunk 1** (`8cedeab`): benchmark JSONL format + spec; 18 tests.
- **Chunk 2** (`0e64e4c`): five from-scratch metrics; 18 tests incl.
  `ir_measures` cross-check (all five metrics match to 1e-9).
- **Chunk 3** (`b038175`): runner + method registry + committed fixture
  benchmark; 17 tests. Fixture BM25 (dev, k=10) measured: NDCG@10
  0.8199, MRR 1.0, P@10 0.10, R@10 0.6389, AP 0.6389, 0 failures.
- **Chunk 4** (`e0cbf72`): paired bootstrap + permutation stats,
  sweeps with heatmap; 20 tests (hand-computed p-values); leakage test
  proves train cells never read dev qrels. Suite: 673 passed.
- **Chunk 5** (`d33ae0f`): `atlas eval run`/`compare` CLI (end-to-end
  tests on a throwaway migrated SQLite DB), paired comparison library
  (exact p-value 8/64 = 0.125 pinned by hand arithmetic), CI quality
  floor 0.75 below measured 0.8199. Suite: 686 passed, 4 skipped.
- **Chunk 6 code** (`e80e099` + CI fix `6ecf11b`): SciFact adapter
  (train 809 queries/564 qrels/304 without evidence; dev 300/209/112),
  download script with checksum verification, official-release loader
  support (5,183 corpus docs, all parse to unique `scifact://<doc_id>`),
  `make eval` baseline pipeline. Loader tests: 14/14 passed; full
  suite re-verified at the gate below.
- **ADR 013 + fix** (this chunk): the first real run measured NDCG@10
  0.0000 with 288/300 `QuerySyntaxError` failures - natural-language
  claims vs the boolean parser. The lexical methods now adapt queries
  (analyzer terms, deduplicated, OR-joined). Fixture BM25 (dev, k=10)
  re-measured after the change: NDCG@10 **0.9477**, MRR 1.0, P@10
  0.1667, R@10 0.9444, AP 0.8611, 0 failures (was 0.8199 / 1.0 / 0.10
  / 0.6389 / 0.6389). CI quality floor stays 0.75, now with more
  headroom; the compare test's hand-computed p-value (8/64 = 0.125)
  was re-derived against the new per-query values.

## Exit Gate

- [ ] `docs/evaluation.md` specifies the JSONL format and the
      train/dev honesty policy.
- [ ] All five metrics match hand-computed values (arithmetic in test
      comments) and an independent library (`ir_measures`, TEST-ONLY)
      on a sample run; edge cases tested.
- [ ] One command (`make eval` / `atlas eval run`) produces a full
      report from a config file; the report contains metrics, per-query
      breakdown, latency percentiles, failures, and all stamps; a
      reproducibility test proves same config → identical metrics.
- [ ] Sweeps produce tables + heatmaps, tune only on train queries,
      and report held-out numbers.
- [ ] A paired significance test (bootstrap CI + permutation p-value)
      appears in comparison reports.
- [ ] Baseline report v1 (Boolean vs TF-IDF vs BM25 vs BM25F) exists
      under `docs/benchmarks/` as generated output from real runs.
- [ ] CI fails if fixture BM25 NDCG@10 drops below the stored
      threshold; SciFact-scale runs are manual.
- [ ] `atlas eval run` / `atlas eval compare` work; the method registry
      accepts new methods without framework changes (tested with a
      stub method standing in for Phase 7).
- [ ] All tests pass; `ruff` and `mypy --strict` clean; CI green on the
      final push; evidence recorded here.