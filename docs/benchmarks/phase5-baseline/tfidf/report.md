# Evaluation report - scifact (dev split)

- method: **tfidf**, k = 10
- ranking: k1 = 1.5, b = 0.75, field_weights = default
- latency: warmup = 2, repeats = 5
- failures: 0

## Stamps

- git commit: `c34a4c74314d9b1aad94450836337e084d942662`
- timestamp (UTC): 2026-12-18T23:43:51+00:00
- index: 5183 docs, 1 segments, manifest v2, segment format v1
- machine: Windows-11-10.0.26300-SP0 / Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / Python 3.13.7

## Aggregate metrics

| metric | mean | queries | excluded |
|---|---|---|---|
| precision@10 | 0.0590 | 300 | 0 |
| recall@10 | 0.8883 | 188 | 112 |
| reciprocal_rank | 0.4615 | 300 | 0 |
| average_precision | 0.7259 | 188 | 112 |
| ndcg@10 | 0.7684 | 188 | 112 |

## Latency (all measured runs)

P50 = 224.158 ms, P95 = 526.866 ms, P99 = 692.211 ms over 1500 runs (mean 243.483 ms)

## Best queries (NDCG@k)

- scifact-dev-100: 1.0000
- scifact-dev-1012: 1.0000
- scifact-dev-1062: 1.0000

## Worst queries (NDCG@k)

- scifact-dev-993: 0.0000
- scifact-dev-873: 0.0000
- scifact-dev-784: 0.0000
