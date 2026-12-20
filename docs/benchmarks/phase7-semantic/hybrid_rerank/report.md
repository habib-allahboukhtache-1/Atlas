# Evaluation report - scifact (dev split)

- method: **hybrid_rerank**, k = 10
- ranking: k1 = 1.5, b = 0.75, field_weights = default
- latency: warmup = 2, repeats = 5
- failures: 0

## Stamps

- git commit: `7aaab88c3bb3f6de4ff59d453e950f4c67a1bc04`
- timestamp (UTC): 2026-12-20T22:59:33+00:00
- index: 5183 docs, 1 segments, manifest v2, segment format v1
- machine: Windows-11-10.0.26300-SP0 / Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / Python 3.13.7

## Aggregate metrics

| metric | mean | queries | excluded |
|---|---|---|---|
| precision@10 | 0.0647 | 300 | 0 |
| recall@10 | 0.9525 | 188 | 112 |
| reciprocal_rank | 0.5114 | 300 | 0 |
| average_precision | 0.8068 | 188 | 112 |
| ndcg@10 | 0.8436 | 188 | 112 |

## Latency (all measured runs)

P50 = 3004.347 ms, P95 = 5953.371 ms, P99 = 9821.383 ms over 1500 runs (mean 4266.857 ms)

## Best queries (NDCG@k)

- scifact-dev-100: 1.0000
- scifact-dev-1012: 1.0000
- scifact-dev-1019: 1.0000

## Worst queries (NDCG@k)

- scifact-dev-619: 0.0000
- scifact-dev-540: 0.0000
- scifact-dev-475: 0.0000
