# ATLAS Roadmap (post-v1.0)

Everything consciously deferred, with the reason. The old
`parking-lot.md` is superseded by this file (kept as history).

## Shipped after being parked

- Compare view (parked in Phase 6, built in Phase 7).
- Semantic/hybrid/rerank in the UI and in evaluation (Phase 7).
- Crawler, workers, incremental indexing (Phase 8).
- Control room, Search Lab (Phase 9).

## Deferred - with reasons

### Retrieval & ranking
- **Learning-to-rank (XGBoost/LightGBM)**: only after v1.0, and only if it beats the tuned baseline on held-out queries (the honest bar we set in Phase 7).
- **Full Robertson-Zaragoza BM25F**: our weighted per-field BM25F is the documented simpler choice (ADR 010); revisit with field-qualified benchmark queries.
- **Dense-sparse hybrid (SPLADE)**: a different embedding paradigm; would need its own evaluation before any claim.
- **Phrase-aware scoring** (proximity in scores, not just matching): parked since Phase 4.
- **Multilingual embeddings / Arabic-Darija analyzer**: a new model and a new analyzer each - their own mini-releases.

### Query & UI
- **Phonetic matching** (Soundex/Metaphone) for name queries.
- **Symmetric-delete spelling** alternative to the BK-tree.
- **Snippet casing**: snippets come from normalized (lowercased) text; mapping back needs an offset map through the lowercase step.
- **Web fonts / serif reading theme**: system stacks keep zero network dependency (ADR 017).
- **Index constellation** (PLAN § 2.4 A) and **pipeline theater** (§ 2.4 G): visual projects of their own; the data exists (Phase 7 embeddings, Phase 1 pipeline) but each deserves its own phase.
- **Admin "search history" drawer** and similar conveniences.

### Dependencies to watch
- **pillow** (transitive via pypdf and matplotlib): CVE-2026-137940 has
  no fixed release yet (13.0.0 is the latest). Waived in CI with the
  reason in `.github/workflows/ci.yml`; image-handling paths are unseen
  by ATLAS (text extraction only). Upgrade as soon as a fix ships.

### Infrastructure
- **OpenTelemetry tracing**: no hosted backend allowed; a local collector stack is out of scope; stage timings and job statuses already carry the same information (ADR 026).
- **Prometheus/Grafana containers**: `/metrics` is scrape-compatible; the built-in control room must stand alone (ADR 026).
- **Pre-aggregated analytics rollups**: on-demand SQL aggregates suffice at current volume.
- **Multi-process/distributed cache** (Redis-scale): single-process LRU only.
- **Distributed job queue beyond Redis** (Kafka/NATS): the Queue interface keeps it swappable (ADR 022).
- **JS-rendering crawler**: would need a headless browser dependency.
- **Wildcard allowlist / per-path robots extensions / DNS-rebinding-proof connecting**: documented residual risks (ADR 023).
- **HNSW tuning for large collections**: exact search is fine at current scale (ADR 020).
- **Sharded index cluster over gRPC**: post-v1.0 expansion.
- **ONNX Runtime rerank optimization**: the cross-encoder latency is measured and acceptable at top-20.

### Data & evaluation
- **Additional BEIR datasets** (NFCorpus, ...): license checks first.
- **Personal gold set** (PLAN § 4.1): 30-50 hand-labeled queries over the demo corpus - valuable, needs human labeling time.
- **Learning curves / effect sizes**: more statistics than the current paired tests.
- **Cache-warm latency isolation** in eval reports.
