# Phase 5, in plain language: measuring search honestly

Phase 4 made the engine rank results; Phase 5 makes us able to *prove*
the ranking is good — with our own code, on real data, and with every
number traceable to a run. The whole pipeline is one command:
`make eval` downloads SciFact (checksum-verified), converts its claims
to the benchmark format, ingests and indexes the corpus, evaluates four
methods, compares them pairwise, sweeps BM25 parameters on the train
split, and writes the baseline report under `docs/benchmarks/`.

## The benchmark format: three JSONL record types

Everything the evaluator consumes is a line-oriented JSON record —
queries (`query_id`, `text`), qrels (`query_id`, `doc_id`,
`relevance`), runs (`query_id`, `doc_id`, `rank`, `score`). Loading is
strict: a bad line fails with `file:line:field`, duplicates are
rejected, nothing is silently skipped. The normative spec is
`docs/evaluation.md`.

SciFact is not stored in this format: a tested adapter
(`scifact_adapter.py`) converts its claims files — query id
`scifact-<split>-<claim-id>`, one qrel per evidence doc with at least
one annotation, relevance 1. The 5,183-doc corpus goes through the
*same* Phase 1 ingestion pipeline as any website.

## Five metrics, from scratch, cross-checked

P@K (denominator is always K), R@K, MRR, MAP and NDCG@K are
implemented in `evaluation/metrics.py` with graded relevance: linear
gain, discount 1/log2(i+1), IDCG from the qrels sorted by relevance.
Queries with no relevant docs return **None** per query and are
excluded from macro means *with counts reported* — the undefined is
visible, never zero-filled. Tiny hand-computed examples with the
arithmetic in test comments pin every formula, and a TEST-ONLY extra
(`pip install .[crosscheck]`) matches all five against `ir_measures`
to 1e-9. No search library exists anywhere in `src/`.

Natural-language queries need one adaptation (ADR 013): the boolean
parser rejects punctuation, so the lexical methods run claim text
through the standard analyzer, deduplicate the surviving terms and
join them with `OR` — union candidates, summed per-term scores. This
matters: the first real run measured NDCG@10 **0.0000** with 288/300
`QuerySyntaxError` failures, and the framework *counted and reported*
every failure instead of hiding it.

## One config file → one report

`atlas eval run --config eval.toml` (or the runner library directly)
turns a typed config — analyzer, method, k, ranking parameters,
latency settings — into `report.json` / `report.md` / `runs.jsonl`:
the metrics table, the per-query breakdown with best/worst, latency
P50/P95/P99 from warm-up + repeated timed runs, failure list, and
honesty stamps: git commit, index version, dataset, machine,
timestamp. A reproducibility test proves the same config yields
identical metrics. The method registry is the Phase 7 seam: semantic
or hybrid methods register by name and the framework does not change
(a stub method in the tests proves it).

## Statistics that refuse to round things up

Comparing two methods (`atlas eval compare`) aligns reports by query,
errors on mismatched splits/k/benchmarks, excludes queries with
undefined metrics *with counts*, then runs two seeded, from-scratch
tests: a paired bootstrap percentile CI on the mean difference and a
sign-flip permutation p-value (all 2^n sign assignments enumerated up
to n = 20 — exact, no scipy). Real result on SciFact dev: BM25 beats
TF-IDF by +0.0326 NDCG@10, 95% CI [+0.0096, +0.0583], p = 0.0075.

## Tuning never sees the test set

Sweeps (BM25 k1 × b grid, tables + heatmap) run on the **train**
split only — a test poisons the dev file and proves train cells
cannot change (structural leakage prevention). The best cell is then
reported unchanged on held-out dev. On SciFact the honest outcome:
the train-best cell (k1 = 1, b = 0.4) scored 0.7955 on dev — *below*
the untuned BM25's 0.8011. Reported as measured; not tuned further.

## What the baseline actually measured (SciFact dev, k = 10)

| method | NDCG@10 | MRR | failures |
|---|---|---|---|
| boolean | 0.0033 | 0.0008 | 0 |
| tfidf | 0.7684 | 0.4615 | 0 |
| bm25 | 0.8011 | 0.4794 | 0 |
| bm25f | 0.8011 | 0.4794 | 0 |
| bm25-tuned (train-best cell) | 0.7955 | 0.4771 | 0 |

Boolean is near-zero *by construction*: no scoring means matches come
back in doc-UUID order — it measures union recall, not ranking. BM25F
ties BM25 exactly because query adaptation yields body-only terms,
where BM25F reproduces plain BM25 by construction (ADR 010) — a real
finding, parked, not hidden. Full report:
`docs/benchmarks/phase5-baseline/summary.md`.

## CI: a fast floor, not a slow ceiling

CI runs a committed 28-doc fixture benchmark and fails if BM25
NDCG@10 drops below a stored floor (`quality_thresholds.json`,
currently 0.75 against a measured 0.9477). SciFact-scale runs stay
manual (`make eval`, ~2 hours) — the gate is seconds, the evidence is
the report.

## Review questions

1. A dev query has an empty `evidence` object. Walk through what the
   adapter, the metrics layer and the report each do with that query,
   and explain why NDCG is *excluded with a count* rather than
   reported as 0.
2. Why does the sign-flip permutation test enumerate all 2^n sign
   assignments for n ≤ 20 queries, and what exactly does "two-sided"
   count in that enumeration? (Hint: think about the three zero-diff
   queries in the fixture oracle comparison and why its p-value is
   16/64.)
3. The train-best BM25 cell (k1 = 1, b = 0.4) scored *worse* on dev
   (0.7955) than untuned BM25 (0.8011). Explain what the train/dev
   split was for, why re-tuning on dev to "fix" this would destroy
   the evaluation's honesty, and what the correct response to this
   measurement is.