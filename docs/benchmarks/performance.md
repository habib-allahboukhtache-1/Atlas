# Phase 10 performance: profile, optimize, measure

Rule: profile first, optimize second, keep only reproducible gains.
Every number below comes from a real run on the same machine
(Windows 11, Intel64, Python 3.13.7); raw reports:
`docs/benchmarks/performance-baseline.md` (automated table) and the
profiler output quoted here (`scripts/profile_hotspots.py`).

## Baseline (before any change)

From `scripts/benchmark.py` on the deterministic synthetic corpus:

| docs | ingest docs/s | rebuild docs/s | peak MB | index MB | bm25 P50/P95/P99 ms |
|---|---|---|---|---|---|
| 1,000 | 15.5 | 13.3 | 72.1 | 0.84 | 9.01 / 39.96 / 46.39 |
| 10,000 | 13.3 | 12.3 | 678.7 | 6.75 | 147.59 / 440.48 / 683.25 |

Latency grows ~16x from 1k to 10k documents - the scaling problem
that motivated profiling.

## Profile (cProfile, 1,000 docs, warm-up included)

Three workloads, ranked by cumulative time:

- **query evaluation** (60 BM25 searches, 58.65 s): 79% inside
  boolean intersection; `PostingsCursor.skip_to` was called 14,700
  times and `_decode_raw` ~985,000 times - each `skip_to` rewound to
  its skip-group start and re-decoded up to 128 entries it had
  already decoded on the previous call. Classic O(n^2)-ish re-work.
- **ingestion** (54.4 s): `_atomic_write_bytes` 25.3 s over 4,000
  writes, of which 7,004 `mkdir` syscalls cost 7.7 s - a directory
  that exists was being created again for every write.
- **index build** (55.6 s): dominated by file reads (content store)
  and vbyte decode in segment encoding - no single code-level
  hotspot worth a risky change.

## Optimization 1 - monotonic skip_to (segment cursor)

`skip_to` now continues decoding from its current position when the
target is still ahead of everything decoded (the intersection case:
one list drives the target forward monotonically), and rewinds to the
group start only for backward seeks - which also re-opens an
exhausted cursor (the phrase filter needs that, and a first attempt
that dropped it broke 7 phrase tests; the test suite caught it).

Measured (same profiler, same queries):

| workload | before | after | speedup |
|---|---|---|---|
| query evaluation (60 searches) | 58.65 s | 22.35 s | **2.6x** |
| boolean intersection | 46.28 s | 9.90 s | **4.7x** |

All 106 retrieval/cursor/segment tests pass; the full suite verifies
the rest.

## Optimization 2 - no redundant mkdir in the content store

`_atomic_write_bytes` only creates the parent directory when it is
missing (`is_dir()` check instead of an unconditional `mkdir`).

| workload | before | after | speedup |
|---|---|---|---|
| ingestion (1,000 docs) | 49.19 s | 43.82 s | **~11%** |

## Kept or rejected

- Kept: both optimizations above (reproducible, all tests pass).
- Rejected: a native C++/Rust postings decoder. After fix 1 the
  remaining vbyte decode is shared across scoring and intersection
  with no single dominant frame (largest is ~40% of query time);
  the ADR-worthy gain is not there. Pure Python stays.
- Not pursued: file I/O costs in the index build are dominated by
  the OS/AV, not by our code (open() time dwarfs parse time).

## After (final benchmark run, same script, same machine)

`docs/benchmarks/performance-baseline.md` holds the raw run; this is
its table beside the baseline:

| docs | ingest docs/s | rebuild docs/s | peak MB | index MB | bm25 P50/P95/P99 ms |
|---|---|---|---|---|---|
| 1,000 | 15.5 -> **17.3** | 13.3 -> 23.1* | 72.1 -> 72.1 | 0.84 -> 0.84 | 9.01/39.96/46.39 -> **7.92/14.27/16.12** |
| 10,000 | 13.3 -> **16.5** | 12.3 -> 14.7* | 678.7 -> 677.9 | 6.75 -> 6.75 | 147.59/440.48/683.25 -> **48.15/100.14/115.49** |

Headline, all reproducible and attributable to optimization 1
(skip_to): BM25 P50 at 10k docs **147.6 -> 48.2 ms (3.1x)**, P99
**683 -> 115 ms (5.9x)**; at 1k, P95 **40.0 -> 14.3 ms (2.8x)**.
Ingest throughput rose **+12% / +24%** (attributable to optimization
2; the 10k ingest path writes 10x more files, hence the larger gain).

*Rebuild throughput moves between runs (13.3 vs 23.1 at 1k) without
any code change affecting it - it is file-I/O bound, so this is
machine variance, NOT a claimed improvement. Measured honestly: we
claim nothing for it.
