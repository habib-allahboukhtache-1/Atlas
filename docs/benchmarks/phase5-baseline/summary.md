# Phase 5 baseline report v1 - SciFact (dev split)

Produced by `make eval` (`scripts/run_phase5_baseline.py`). Every number
comes from the real runs this script performed; nothing is estimated.

## Stamps

- git commit: `2e28323ec27dfdb4431fa865b928b8cac1f14a75`
- timestamp (UTC): 2026-12-18T23:05:57+00:00
- index: 5183 docs, 1 segments, manifest v2, segment format v1
- machine: Windows-11-10.0.26300-SP0 / Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / Python 3.13.7
- queries: dev = 300, train (sweep only) = 809; k = 10; latency = warmup 2 + 5 measured runs per query

## Aggregate metrics (dev)

| method | NDCG@10 | MRR | P@10 | R@10 | MAP | P50/P95/P99 ms | failures |
|---|---|---|---|---|---|---|---|
| boolean | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 45.2/168.9/172.6 | 288 |
| tfidf | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 84.8/289.5/330.1 | 288 |
| bm25 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 115.1/292.4/325.5 | 288 |
| bm25f | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 82.8/280.8/339.5 | 288 |
| bm25-tuned | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 97.2/276.2/331.6 | 288 |

## Paired comparisons (ndcg@10, dev)

- **bm25 vs boolean**: mean diff +0.0000, 95% CI [+0.0000, +0.0000], p = 1 (exact), winner **tie** (292 excluded)
- **bm25 vs tfidf**: mean diff +0.0000, 95% CI [+0.0000, +0.0000], p = 1 (exact), winner **tie** (292 excluded)
- **bm25f vs bm25**: mean diff +0.0000, 95% CI [+0.0000, +0.0000], p = 1 (exact), winner **tie** (292 excluded)

## Sweep (train split, BM25 k1 x b)

Best cell on train: **b=0, k1=0.6** (train ndcg@10 = 0.0000)

Table: `sweep-train.md`, heatmap: `sweep-heatmap.png`. The best cell was
then evaluated unchanged on dev as `bm25-tuned` (tuning never saw dev).

## Notes

- Claims without evidence produce queries with no qrels; they are
  excluded from undefined metrics and counted in each report.
- Per-query breakdowns, raw runs and full stamps live in the per-method
  subdirectories (`report.md`, `report.json`, `runs.jsonl`).
