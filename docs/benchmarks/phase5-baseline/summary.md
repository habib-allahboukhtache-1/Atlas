# Phase 5 baseline report v1 - SciFact (dev split)

Produced by `make eval` (`scripts/run_phase5_baseline.py`). Every number
comes from the real runs this script performed; nothing is estimated.

## Stamps

- git commit: `c34a4c74314d9b1aad94450836337e084d942662`
- timestamp (UTC): 2026-12-18T23:35:19+00:00
- index: 5183 docs, 1 segments, manifest v2, segment format v1
- machine: Windows-11-10.0.26300-SP0 / Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / Python 3.13.7
- queries: dev = 300, train (sweep only) = 809; k = 10; latency = warmup 2 + 5 measured runs per query

## Aggregate metrics (dev)

| method | NDCG@10 | MRR | P@10 | R@10 | MAP | P50/P95/P99 ms | failures |
|---|---|---|---|---|---|---|---|
| boolean | 0.0033 | 0.0008 | 0.0007 | 0.0106 | 0.0013 | 73.6/176.3/226.5 | 0 |
| tfidf | 0.7684 | 0.4615 | 0.0590 | 0.8883 | 0.7259 | 224.2/526.9/692.2 | 0 |
| bm25 | 0.8011 | 0.4794 | 0.0620 | 0.9235 | 0.7593 | 268.2/628.8/777.5 | 0 |
| bm25f | 0.8011 | 0.4794 | 0.0620 | 0.9235 | 0.7593 | 243.9/568.1/738.7 | 0 |
| bm25-tuned | 0.7955 | 0.4771 | 0.0613 | 0.9129 | 0.7543 | 232.5/535.1/685.5 | 0 |

## Paired comparisons (ndcg@10, dev)

- **bm25 vs boolean**: mean diff +0.7978, 95% CI [+0.7529, +0.8408], p = 0 (sampled), winner **a** (112 excluded)
- **bm25 vs tfidf**: mean diff +0.0326, 95% CI [+0.0096, +0.0583], p = 0.0075 (sampled), winner **a** (112 excluded)
- **bm25f vs bm25**: mean diff +0.0000, 95% CI [+0.0000, +0.0000], p = 1 (sampled), winner **tie** (112 excluded)

## Sweep (train split, BM25 k1 x b)

Best cell on train: **b=0.4, k1=1** (train ndcg@10 = 0.8354)

Table: `sweep-train.md`, heatmap: `sweep-heatmap.png`. The best cell was
then evaluated unchanged on dev as `bm25-tuned` (tuning never saw dev).

## Notes

- Claims without evidence produce queries with no qrels; they are
  excluded from undefined metrics and counted in each report.
- Per-query breakdowns, raw runs and full stamps live in the per-method
  subdirectories (`report.md`, `report.json`, `runs.jsonl`).
