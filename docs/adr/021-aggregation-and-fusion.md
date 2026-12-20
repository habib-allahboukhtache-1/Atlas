# ADR 021: Chunk-to-document aggregation and hybrid fusion

- Status: accepted (2026-12-20, Phase 7)

## Context

Vector search returns chunks; users read documents. Hybrid search
must combine a lexical ranking (BM25 scores, unbounded scale) with
a vector ranking (cosine, [-1, 1]) without pretending the scales
are comparable. Both choices must be deterministic (the engine's
`(score desc, UUID asc)` tie-break discipline, ADR 011) and
explainable: every fused score decomposes into per-retriever
ranks/contributions the X-ray can show.

## Decision

**Aggregation: best chunk (max-pooling).** A document's semantic
score is the maximum cosine over its chunks; its semantic snippet
is that best chunk (offsets into the source body, ADR 018).
Ties within a document break to the smallest chunk index.
Rationale: a document is relevant if *some passage* answers the
query; mean-pooling punishes long documents with one strong
passage, and sum-pooling rewards length. Max-pooling is the
simpler, standard choice - its known bias (long documents get
more lottery tickets) is recorded here and visible in evaluation.

**Fusion: Reciprocal Rank Fusion (primary).**

```
rrf(d) = sum over retrievers r of  1 / (k + rank_r(d))     (absent = 0)
```

k configurable, default 60 (the value from the original RRF
paper's typical range; ours is a config default, tuned on train
queries only - see evaluation). RRF is scale-free: it consumes
ranks, so BM25's unbounded scores and cosine's bounded scores
meet fairly, and a document present in only one list still scores.

**Weighted score fusion (comparison method).** Each list's scores
are min-max normalized to [0, 1] (a constant list normalizes to
1.0 for its members), then combined with typed-config weights
(`lexical_weight`/`semantic_weight`, default 0.5/0.5; relative
weight is what matters). Registered in evaluation as
`hybrid_weighted` for comparison; not exposed in the API enum.

**Ranking determinism.** Fused lists sort by `(score desc,
doc UUID asc)` - identical discipline to the lexical engine.

**Explain decomposition.** Components fsum exactly to the fused
score (ADR 011 invariant carried over): `rrf@lexical` and
`rrf@semantic` components hold each retriever's RRF term, with
detail strings carrying the raw BM25 score, the cosine
similarity, and both ranks. Reranking (ADR 019) replaces the
final score with the cross-encoder score; its components are
`fusion@rrf` (pre-rerank fused score) + `rerank@cross_encoder`
(delta = final - fused), so the delta is itself a component and
the sum still equals the displayed score.

Formulas and a hand-computed worked example live in
`docs/algorithms/fusion.md`; tests pin the arithmetic exactly
(fractions, not floats) per AGENTS.md rule 2.

## Consequences

- `hybrid` and `hybrid_rerank` scores are not comparable to BM25
  scores numerically - by design; the X-ray shows the parts.
- Semantic-only `total` counts documents aggregated from the
  retrieved chunk depth (configurable), never the whole corpus:
  dense retrieval without a threshold would otherwise call every
  document a result.
