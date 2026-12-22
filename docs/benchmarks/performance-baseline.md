# Phase 10 performance baseline - real runs

Produced by `make bench` (`scripts/benchmark.py`). Every number below was
measured in this run on this machine; nothing is estimated. Synthetic
corpora are generated deterministically (seed 42) and clearly labeled.

## Machine and settings

- timestamp (UTC): 2026-12-22T02:16:26+00:00
- platform: Windows-11-10.0.26300-SP0
- processor: Intel64 Family 6 Model 183 Stepping 1, GenuineIntel
- python: 3.13.7
- corpus: deterministic synthetic SciFact-shape JSONL (seeded Zipf words,
  40-300 words/doc); queries: 30 three-word queries from the vocabulary
- query protocol: warm-up 3 + 5 repeats per query, k=10, pooled timings
- methods: bm25, bm25f

## Results

| docs | corpus MB | ingest docs/s | rebuild docs/s | rebuild MB/s | peak MB | index MB | segments |
|---|---|---|---|---|---|---|---|
| 1000 | 1.64 | 17.3 | 23.1 | 0.038 | 72.1 | 0.84 | 1 |
| 10000 | 16.19 | 16.5 | 14.7 | 0.024 | 677.9 | 6.75 | 1 |

## Query latency (ms, P50/P95/P99)

| docs | method | n | P50 | P95 | P99 |
|---|---|---|---|---|---|
| 1000 | bm25 | 150 | 7.92 | 14.27 | 16.12 |
| 1000 | bm25f | 150 | 7.85 | 14.25 | 16.34 |
| 10000 | bm25 | 150 | 48.15 | 100.14 | 115.49 |
| 10000 | bm25f | 150 | 45.45 | 100.22 | 127.72 |

## Embedding throughput

- not measured in this run (semantic methods off)

## Notes

- SQLite metadata store + local files (the dev stack), single process.
- Latency includes snippet-free engine search only (k=10, no API layer).
- Index size is the on-disk segment total (compressed postings).
