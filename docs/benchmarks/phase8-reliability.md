# Phase 8 measurements - real runs

Produced by `scripts/measure_phase8.py`. Every number is measured on
this machine in this run; nothing is estimated. The crawl runs against
the committed FAKE web site only (never a real website).

## Machine and settings

- timestamp (UTC): 2026-12-21T14:35:57+00:00
- platform: Windows-11-10.0.26300-SP0
- processor: Intel64 Family 6 Model 183 Stepping 1, GenuineIntel
- python: 3.13.7
- crawl: requests_per_second=1000 (no politeness wait), fake site, depth 3
- indexing: fixture corpus (28 docs), one batch, one commit
- embedding: default open-source model, batch 32, CPU

## Results

- crawl throughput (fake site): **21.4 requests/s** (6 pages delivered)
- indexing throughput: **609.8 docs/s** (one atomic batch of 28)
- embedding throughput: **26.9 chunks/s**
- recovery after an abandoned claim: **6.8 ms** (reaper + re-claim + completion; the real-world floor is the
  configured visibility timeout, 300 s by default)

## Notes

- 28-document fixture corpus: indexing and embedding numbers are
  short-run measurements (small sample, CPU contention absent but the
  warm-up share is large). The SciFact evaluation in Phase 7 measured
  embedding throughput on 5,183 documents separately.
- measured reaper latency this run: 6.8 ms
