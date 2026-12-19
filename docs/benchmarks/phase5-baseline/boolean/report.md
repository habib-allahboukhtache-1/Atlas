# Evaluation report - scifact (dev split)

- method: **boolean**, k = 10
- ranking: k1 = 1.5, b = 0.75, field_weights = default
- latency: warmup = 2, repeats = 5
- failures: 0

## Stamps

- git commit: `c34a4c74314d9b1aad94450836337e084d942662`
- timestamp (UTC): 2026-12-18T23:35:19+00:00
- index: 5183 docs, 1 segments, manifest v2, segment format v1
- machine: Windows-11-10.0.26300-SP0 / Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / Python 3.13.7

## Aggregate metrics

| metric | mean | queries | excluded |
|---|---|---|---|
| precision@10 | 0.0007 | 300 | 0 |
| recall@10 | 0.0106 | 188 | 112 |
| reciprocal_rank | 0.0008 | 300 | 0 |
| average_precision | 0.0013 | 188 | 112 |
| ndcg@10 | 0.0033 | 188 | 112 |

## Latency (all measured runs)

P50 = 73.628 ms, P95 = 176.261 ms, P99 = 226.519 ms over 1500 runs (mean 81.513 ms)

## Best queries (NDCG@k)

- scifact-dev-115: 0.3333
- scifact-dev-1163: 0.2891
- scifact-dev-100: 0.0000

## Worst queries (NDCG@k)

- scifact-dev-993: 0.0000
- scifact-dev-985: 0.0000
- scifact-dev-982: 0.0000
