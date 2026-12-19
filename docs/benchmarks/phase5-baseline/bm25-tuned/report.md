# Evaluation report - scifact (dev split)

- method: **bm25**, k = 10
- ranking: k1 = 1.0, b = 0.4, field_weights = default
- latency: warmup = 2, repeats = 5
- failures: 0

## Stamps

- git commit: `c34a4c74314d9b1aad94450836337e084d942662`
- timestamp (UTC): 2026-12-19T01:05:44+00:00
- index: 5183 docs, 1 segments, manifest v2, segment format v1
- machine: Windows-11-10.0.26300-SP0 / Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / Python 3.13.7

## Aggregate metrics

| metric | mean | queries | excluded |
|---|---|---|---|
| precision@10 | 0.0613 | 300 | 0 |
| recall@10 | 0.9129 | 188 | 112 |
| reciprocal_rank | 0.4771 | 300 | 0 |
| average_precision | 0.7543 | 188 | 112 |
| ndcg@10 | 0.7955 | 188 | 112 |

## Latency (all measured runs)

P50 = 232.473 ms, P95 = 535.149 ms, P99 = 685.539 ms over 1500 runs (mean 253.079 ms)

## Best queries (NDCG@k)

- scifact-dev-100: 1.0000
- scifact-dev-1012: 1.0000
- scifact-dev-1024: 1.0000

## Worst queries (NDCG@k)

- scifact-dev-619: 0.0000
- scifact-dev-598: 0.0000
- scifact-dev-475: 0.0000
