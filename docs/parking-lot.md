# ATLAS Parking Lot (history - superseded by docs/roadmap.md)

This document tracks ideas, enhancements, and stretch goals deferred from earlier phases to maintain focus on the current phase objectives.

> **Phase 10**: every item below was triaged into `docs/roadmap.md`
> (resolved, shipped after being parked, or deferred with a reason).
> This file stays as history.

## Phase 1: Ingestion
- MinHash / SimHash near-duplicate detection for web ingestion.
- Custom extractors for specialized file types (e.g., EPUB, DOCX).
- CSS-aware HTML boilerplate removal (Phase 2 candidate; v1 stdlib extraction is basic).
- PDF title extraction via first-page heading heuristics (ADR 006 defers to v2).
- `pdfplumber`/`pdfminer.six` evaluation if `pypdf` extraction quality is insufficient.

## Phase 2: Text Processing
- Explicit URL/email token handling in the tokenizer (ADR 007 splits them on
  separators; revisit only if Phase 3/4 proves it needed).
- `snowballstemmer` / Porter2 evaluation if hand-rolled Porter quality proves
  insufficient (ADR 007 rejected it for v2; needs a new ADR to revisit).
- `langdetect` / fastText evaluation if stdlib heuristics prove too coarse.
- Serving duplicate/near-duplicate queries over stored MinHash fingerprints
  (fingerprints are produced in Phase 2; querying them is Phase 6).

## Phase 3: Index Core
- Tiered merge policy (Lucene-style size classes) and deletion-fraction
  triggers; the `MergePolicy` seam in `src/atlas/indexing/index.py` keeps
  them swappable (ADR 009 ships threshold-based full merge only).
- Dynamic pruning via WAND / Block-Max WAND algorithm for top-K retrieval acceleration.
- Specialized compression schemes (e.g., Elias-Fano, PForDelta) beyond Variable Byte / Delta encoding.
- Multi-file (Lucene-style) segments if profiling shows single-file
  packaging hurts (ADR 008 defers this).
- Disk-based FST term dictionary for very large vocabularies (ADR 008:
  v1 keeps the dictionary in memory, postings on disk).
- Point-in-time snapshot reads across index commits (Phase 8 concern).

## Phase 5: Evaluation

- Learning curves (metric vs corpus size / vs K sweep beyond the tuned
  grid) and effect-size reporting (Cohen's d etc.) beside the paired
  tests.
- Additional BEIR datasets (NFCorpus et al.) once their licenses are
  verified and recorded in SOURCES.md.
- Full Robertson-Zaragoza BM25F as a sweepable method variant.
- Field-qualified benchmark queries (e.g. `title:term OR body:term`):
  the Phase 5 baseline measured bm25f tying bm25 exactly because ADR
  013 adaptation yields body-only terms, where BM25F reproduces plain
  BM25 by construction (ADR 010). Field-qualified queries would let
  field weights actually differentiate.
- Cache-warm latency isolation (separate retrieval vs scoring timings).
- A generic JSONL loader with a configurable source scheme (the fixture
  benchmark currently borrows the Phase 1 SciFact-format loader, so its
  ids read `scifact://fixture-NN`; cosmetic only).

## Phase 6: Search & API
- Phonetic matching (Soundex / Metaphone) for name queries.
- Symmetric-delete spelling correction (ADR 015 chose the BK-tree).
- Persistent popular-query log (in-process only for v0.1; storage is
  Phase 9 analytics territory).
- Snippet casing: v1 snippets come from the analyzer-normalized text
  (offsets point there - Phase 2 invariant), which is lowercased;
  mapping highlights back onto original casing needs an offset map
  through the lowercase step.
- Snippet edge fidelity: slices run between kept-token boundaries, so
  stop words or punctuation directly at a document edge fall outside
  the snippet; widening the slice needs the pre-filter token spans.
- Phrase-adjacent highlight merging: v1 highlights each phrase word
  individually; merging contiguous words into one `<mark>` run is a
  display refinement.
- Web fonts / serif long-form reading theme (ADR 017: system stacks
  for v0.1).
- Multi-process / distributed response cache (Redis-scale is Phase 8+).
- "What if" X-ray controls (live k1/b re-scoring, PLAN § 2.4 C):
  Phase 6 X-ray shows the real breakdown only.
- Index constellation, Search Lab, pipeline theater
  (PLAN § 2.4 A/F/G): later phases per the UI growth plan.
  (Compare view was parked here in Phase 6 and built in Phase 7.)
- Admin endpoints and control-room UI: Phase 9 - deliberately absent
  from the Phase 6 API.

## Phase 7: Semantic & Hybrid
- Cross-encoder reranking optimization using ONNX Runtime for CPU acceleration.
- Dense-sparse hybrid search with SPLADE.
- Semantic "similar documents" endpoint (the Phase 6 document page
  ships lexical similarity only; a vector-neighbour variant could
  join it once embeddings are generally available).
- Approximate (HNSW) vector search tuning for large collections -
  Phase 7 collections run exact search (ADR 020); revisit when a
  corpus outgrows exact scan.
- Index constellation and Search Lab (PLAN § 2.4 A/F) remain
  parked after Phase 7: constellation needs embedding projections
  at UI scale, Search Lab needs a wider configuration surface.

## Phase 8: Crawler & Workers
- JavaScript-rendering crawler (headless browser) for SPA pages.
- Distributed queue beyond a single Redis (Kafka/NATS) - the Queue
  interface keeps it swappable (ADR 022).
- Wildcard domain allowlist entries and per-path robots extensions.
- Distributed politeness across machines (per-domain leases are
  process-local in v1).
- DNS-rebinding-proof connecting (resolve -> pin IP -> connect):
  documented residual risk in ADR 023.

## Phase 9: Analytics & Control Room
- OpenTelemetry tracing (API -> retrieval -> fusion -> rerank): parked
  per ADR 026 - no hosted backend allowed, a local collector stack is
  out of scope, and stage timings + job statuses already carry the
  same information.
- Prometheus/Grafana containers next to the built-in control room:
  `/metrics` is scrape-compatible, but the dashboards must stand
  alone (ADR 026); add them only if an external scrape is wanted.
- Rollup/pre-aggregated analytics tables: on-demand SQL aggregates
  are enough at dev traffic; revisit at production volume.
- Index constellation and pipeline theater (PLAN § 2.4 A/G): still
  parked after Phase 9.

## Phase 12: Expansion (Post v1.0)
- Learning-to-Rank (LTR) model using XGBoost / LightGBM.
- Multilingual and Arabic/Darija custom stemmer and morphological analyzer.
- Distributed sharded index cluster over gRPC.
