# Evaluation report - scifact (dev split)

- method: **semantic**, k = 10
- ranking: k1 = 1.5, b = 0.75, field_weights = default
- latency: warmup = 2, repeats = 5
- failures: 0

## Stamps

- git commit: `7aaab88c3bb3f6de4ff59d453e950f4c67a1bc04`
- timestamp (UTC): 2026-12-20T20:17:49+00:00
- index: 5183 docs, 1 segments, manifest v2, segment format v1
- machine: Windows-11-10.0.26300-SP0 / Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / Python 3.13.7

## Aggregate metrics

| metric | mean | queries | excluded |
|---|---|---|---|
| precision@10 | 0.0647 | 300 | 0 |
| recall@10 | 0.9426 | 188 | 112 |
| reciprocal_rank | 0.4797 | 300 | 0 |
| average_precision | 0.7558 | 188 | 112 |
| ndcg@10 | 0.8035 | 188 | 112 |

## Latency (all measured runs)

P50 = 115.945 ms, P95 = 159.605 ms, P99 = 279.414 ms over 1500 runs (mean 119.508 ms)

## Best queries (NDCG@k)

- scifact-dev-1012: 1.0000
- scifact-dev-1019: 1.0000
- scifact-dev-1020: 1.0000

## Worst queries (NDCG@k)

- scifact-dev-619: 0.0000
- scifact-dev-475: 0.0000
- scifact-dev-314: 0.0000
