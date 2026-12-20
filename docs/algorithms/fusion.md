# Hybrid fusion (Atlas Phase 7, ADR 021)

Formulas for combining the lexical (BM25) and semantic (vector)
rankings. Implementation: `src/atlas/retrieval/fusion.py`. Tests:
`tests/test_fusion.py` (exact fractions, not float tolerance).
Aggregation of chunks to documents: `src/atlas/retrieval/semantic.py`.

## 1. Chunk-to-document aggregation (max-pooling)

A document's semantic score is the cosine of its **best** chunk:

```
sem_score(d) = max over chunks c of d of cos(q, c)
```

Ties inside a document break to the smallest chunk index; the
document list sorts by `(score desc, doc UUID asc)` - the lexical
engine's determinism rule (ADR 011). The best chunk is the
document's semantic snippet (offsets per ADR 018).

## 2. Reciprocal Rank Fusion (primary hybrid)

```
rrf(d) = sum over retrievers r of 1 / (k + rank_r(d))
```

`rank_r(d)` is 1-based; a document absent from a list contributes
0 from that list. `k` is configurable (default 60 in
`FusionConfig`). A document duplicated inside one list counts
once, at its best rank.

### Worked example (pinned in tests)

Lexical ranking: `[A, B, C]`; semantic ranking: `[B, D, A]`;
`k = 60`. Ranks are 1-based positions in each list.

| doc | lexical term | semantic term | RRF score |
|-----|--------------|---------------|-----------|
| A | 1/61 (rank 1) | 1/63 (rank 3) | 0.032266458… |
| B | 1/62 (rank 2) | 1/61 (rank 1) | 0.032522474… |
| C | 1/63 (rank 3) | — | 0.015873016… |
| D | — | 1/62 (rank 2) | 0.016129032… |

Order: `B, A, D, C`. Note D (semantic only, rank 2) beats C
(lexical only, rank 3): RRF compares ranks, not the incomparable
raw scores. Exact ties (same terms, swapped lists) fall back to
the UUID tie-break - covered in `test_rrf_document_in_one_list_only`.

With `k = 1`: B = 1/3 + 1/2 = 5/6 ≈ 0.833333, A = 1/2 + 1/4 = 0.75,
D = 1/3, C = 1/4 - same order, larger spread. Smaller k rewards
top ranks more sharply.

## 3. Weighted score fusion (comparison method)

Each list is min-max normalized over its own scores:

```
norm_r(d) = (score_r(d) - min_r) / (max_r - min_r)   (1.0 if max == min)
fused(d)  = w_lex * norm_lex(d) + w_sem * norm_sem(d)   (absent = 0)
```

Weights from `FusionConfig` (default 0.5 / 0.5; only the ratio
matters). The best score per document wins if a list repeats a
document. Registered in evaluation as `hybrid_weighted`; not in
the API method enum.

### Worked example (pinned in tests)

Lexical: A=10, B=5 → norm A=1.0, B=0.0. Semantic: B=0.8, A=0.2 →
norm B=1.0, A=0.0. Weights 0.5/0.5: A = B = 0.5 (UUID tie-break).
Weights 1.0/0.0: pure lexical order A, B.

## 4. Explain decomposition

Components fsum exactly to the fused score (ADR 011 invariant):
`rrf@lexical` + `rrf@semantic` for hybrid (detail strings carry
the raw BM25 score, cosine similarity and both ranks);
`fusion@rrf` + `rerank@cross_encoder` (the delta) after
reranking. See ADR 021.
