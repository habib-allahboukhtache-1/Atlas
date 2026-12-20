# ADR 020: Vector store - interface, brute-force baseline, Qdrant

- Status: accepted (2026-12-20, Phase 7)

## Context

Phase 7 needs nearest-neighbour search over chunk embeddings with
metadata filtering (domain, date range, content kind, language -
the same four dimensions as lexical filters, ADR 016), top-K, and
score thresholds. The brief mandates Qdrant, with a brute-force
in-memory implementation as the correctness baseline. AGENTS.md
rule 1 permits vector storage libraries (Qdrant named explicitly);
the search logic (chunking, aggregation, fusion) stays ours.

## Decision

`VectorStore` protocol (`src/atlas/embeddings/store.py`) with two
implementations sharing one contract:

- **`BruteForceVectorStore`** - exact cosine scan over in-memory
  numpy arrays. The correctness baseline: small corpora, unit
  tests, and the reference every other implementation must match.
  Deterministic tie-break `(score desc, point_id asc)` mirroring
  the lexical engine's `(score desc, UUID asc)` rule.
- **`QdrantVectorStore`** - `qdrant-client` over a local path
  (embedded mode, tests and single-machine dev) or a URL
  (Docker Compose service `qdrant` in `docker-compose.dev.yml`
  for the real deployment). One collection per embedding version
  (`atlas-chunks-<version-slug>`), cosine distance, point IDs are
  deterministic UUIDv5s of `(doc_id, chunk_index, version)` so
  upserts are idempotent and builds resumable.

Contract (both implementations):

- `upsert(points)` - batch insert/replace by point ID.
- `search(vector, top_k, filters, score_threshold, version)` -
  exact top-K under cosine; metadata filters applied *inside*
  the search (payload conditions / predicate), never post-hoc on
  a truncated list, so filtered results match lexical semantics:
  undated documents never match a date filter, absent dimensions
  never match, dimensions combine with AND.
- Payload carries chunk metadata (doc ID, chunk index, heading,
  offsets, domain, published date, content kind, language,
  embedding model/dim/version) - never chunk text (the content
  store owns text; payloads stay lean and single-sourced).
- `has_point` / `count` for resumable builds; `delete_version`
  removes one embedding version without touching others
  (regeneration under a new model keeps the old queryable).

Determinism note: Qdrant's HNSW index is approximate. Our
collections are small (<= ~50k points in Phase 7 scope) and we
configure exact search (`exact=true` params) / small-collection
settings so local-mode results match brute force bit-for-bit on
the tested samples; the equality test pins this. If a future
corpus needs approximate search, the interface already isolates
the change, and the brute-force baseline remains the arbiter.

## Consequences

- Tests run Qdrant in embedded local mode - no server, no Docker
  required in CI; the compose service is for real deployments.
- New dependency `qdrant-client` (justified: named by the brief
  and AGENTS.md rule 1; carries no search/ranking logic).
- `numpy` is used for vector math in the baseline (exact scan);
  it arrives with sentence-transformers regardless.
