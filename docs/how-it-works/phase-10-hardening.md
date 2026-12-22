# Phase 10, in plain language: making it fast, safe and shippable

Phases 1-9 built the engine, the UI, the workers and the control room.
Phase 10 adds no features - it makes what exists *fast* (with proof),
*safe* (with tests), *documented* and *easy to run*. The rule of the
whole phase: profile first, optimize second, and never quote a number
that was not measured on this machine.

## Performance: measure, profile, fix, measure again

`make bench` generates deterministic synthetic corpora (seeded - the
same seed is byte-identical, pinned by a test), ingests and indexes
them, and records indexing throughput, query latency percentiles per
method, memory and index size, stamped with the machine and settings.
At 10k documents BM25 latency was 147.6 ms P50 - 16x the 1k number -
so the profiler ran before anything was touched.

cProfile named one bottleneck with brutal clarity: 79% of query time
was boolean intersection, and inside it the postings cursor *re-decoded
the same block over and over* - every `skip_to` rewound to its skip
group start even when it had already decoded past it. The fix lets a
forward seek simply continue. Query evaluation dropped 2.6x
(intersection 4.7x); BM25 P50 at 10k fell to 48.2 ms. A second fix
stopped the content store from re-creating directories that exist
(7,004 `mkdir` syscalls in a 1k-document ingest). Both are in
`docs/benchmarks/performance.md` with before/after tables, and both
survived the full suite unchanged.

A native C++ decoder was considered and **rejected**: after the fix no
single hotspot justifies the complexity (the rule said build it only if
the profiler shows the pure-Python version is the bottleneck).

Two honest lessons: the first `skip_to` fix dropped a subtle behavior
(an exhausted cursor must be re-openable for backward seeks) and the
phrase tests caught it immediately; and rebuild throughput varies
between runs with no code change (file I/O), so we claim nothing for
it.

## Robustness: verify, back up, restore

The index is derived data, so recovery is always possible - but only if
you can *prove* the current state. `atlas index verify` re-checks
segment checksums, the manifest hash, per-field token totals, and
dictionary df against postings, and exits non-zero on any problem. A
corrupted byte is detected, and rebuilding from the document store
heals it (tested). `atlas backup` copies index + content + metadata
rows; `atlas restore` puts them back and ends with a verify - a restore
that does not verify is not a restore.

The concurrency test also found a real Windows bug: a reader holding
the manifest open made a commit fail with a sharing violation. The
commit path now retries transient violations (bounded), which is the
standard Windows practice; POSIX never showed it.

## Security

`docs/security.md` is the threat model. The enforced pieces: an
enumeration test walks every route and fails if a non-admin route
answers without a token; rate limiting is configurable (off by default
with the reason written down - see ADR 028); secure headers on every
response; hostile documents stay inert data (tested at the API, and the
UI renders text nodes by construction); the crawler's SSRF checks were
re-tested; a scanner walks the entire git history for secrets (0
found); dependency audits run in CI with a written waiver policy for
the one known unfixable finding.

## Packaging

`docker compose --profile demo up` brings up Postgres, Qdrant, Redis,
the API (migrations first), the frontend, a worker and a one-shot demo
seeder - a stranger gets a working Atlas. The README, architecture,
API, operations and deployment docs were written this phase, and every
performance claim links to its report under `docs/benchmarks/`.

## Review questions

1. The cursor optimization was justified by a profile, and a native
   decoder was rejected by the same profile afterwards. What exactly
   changed between the two decisions, and what would you need to see to
   revisit the native-module question?
2. `atlas restore` runs `verify` and exits non-zero if it fails. Why is
   an unverified restore worse than no restore, and which failure
   classes does verify catch (name at least three)?
3. Rate limiting is off by default while secure headers are always on.
   Argue both sides: what breaks if the limiter defaults on, and why do
   the headers not get the same treatment?
