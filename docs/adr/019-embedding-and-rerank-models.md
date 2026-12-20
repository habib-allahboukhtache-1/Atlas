# ADR 019: Embedding and reranking models

- Status: accepted (2026-12-20, Phase 7)

## Context

Semantic retrieval needs an embedder and (optionally) a
cross-encoder reranker. Constraints: open-source, local, CPU-only,
no paid APIs; models must be configurable; tests must never
download anything. AGENTS.md rule 1 permits embeddings libraries
(Sentence Transformers is the sanctioned one).

## Measured throughput (this dev machine, CPU, real runs)

Fixture corpus, 28 chunks, `batch_size=32`, warm-up excluded
(one-off measurement script, not a test):

| model | dim | chunks/s |
|---|---|---|
| sentence-transformers/all-MiniLM-L6-v2 (embedder) | 384 | 100.9 |
| BAAI/bge-small-en-v1.5 (embedder) | 384 | 48.5 |
| cross-encoder/ms-marco-MiniLM-L-6-v2 (reranker) | - | 128.6 pairs/s |

28 chunks is a small sample - these numbers are short-run
estimates, recorded as such; the Phase 7 SciFact evaluation reports
embedding throughput on 5,183 documents, which is the stable
number. Model load times were dominated by first-time downloads
(94 s for the cross-encoder) and are irrelevant afterwards (HF
cache).

## Decision

- **Default embedder: `sentence-transformers/all-MiniLM-L6-v2`**
  - the fastest measured of the two candidates, 384-dim, the
  standard small CPU model. `BAAI/bge-small-en-v1.5` stays one
  config string away (`ATLAS_SEMANTIC__EMBEDDING__MODEL_NAME`).
- **Default reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2`**
  (configurable, 128.6 pairs/s means a top_n of 20 costs ~150 ms
  measured - which is why the pipeline reports the rerank latency
  in the explanation instead of hiding it).
- **Versioning**: `EmbeddingMetadata(model_name, dim, version)` with
  `version = slug(model)-dim-sha256(model@dim)[:8]`. Every stored
  vector carries it; vector collections are per version (ADR 020);
  re-embedding under a new model writes a new version and leaves
  the old one queryable (no-downtime regeneration). Builds are
  resumable: existing point IDs are skipped (ADR 020).
- **Tests never download models.** `HashingEmbedder` (a
  deterministic bag-of-words hashing fake) and `FakeReranker`
  (word-overlap scoring) stand in for every unit and integration
  test. Exactly one marked slow test
  (`semantic_integration` marker, gated by
  `ATLAS_SEMANTIC_INTEGRATION=1`) loads the real embedder.
- **Dependencies**: `sentence-transformers` and `qdrant-client`
  live in the opt-in `semantic` extra; `numpy` is a base dependency
  for the brute-force baseline. Lazy imports keep the app importable
  without the extra; semantic requests fail honestly with
  `503 semantic_unavailable` instead of crashing.

## Consequences

- CPU inference is the slow path; retrieval depth and rerank top_n
  are configured (defaults 100 chunks / 20 pairs) so latency stays
  tunable and measured, not guessed.
- Reproducibility: model name + version stamp lands in every report
  and API response, so a number is always attributable to a model.
