# ADR 010: Phase 4 Scoring Formulations (TF-IDF cosine, BM25 parameters, BM25F, proximity)

## Context

Phase 4 must ship TF-IDF "with cosine similarity", BM25 with configurable
`k1`/`b`, field-weighted BM25 (BM25F-style), and proximity matching.
Three existing sources of truth interact:

- **ADR 004** locked the TF-IDF and BM25 formulations: TF-IDF is the plain
  sum `Σ tf_sublinear(t,d) · idf(t)`; BM25 uses the Robertson–Spärck Jones
  IDF with the +1 floor, `k1 = 1.5`, `b = 0.75`.
- **`docs/reference-example.md` § 5.3** defines the TF-IDF scores as exactly
  that sum (no vector normalization anywhere in § 5), and § 6 hand-computes
  BM25 with `k1 = 1.5`, `b = 0.75`, `avgdl = 3.4`, tolerance ±0.000001.
  That document is the binding source of truth: "Every BM25 / TF-IDF /
  postings implementation in Atlas must reproduce the numbers in this file."
- The Phase 4 brief asks for "TF-IDF with cosine similarity".

Cosine and the reference sum cannot both be the default: for Q1 = `cat`,
the reference gives D1 = 0.980829, while true cosine gives
`0.980829 / ‖D1‖ = 0.980829 / (0.980829·√3) = 1/√3 ≈ 0.577350`. The
ambiguity is resolved here; the simpler, reference-matching option is the
default.

## Decision

### 1. TF-IDF: ADR 004 sum is the default; cosine is an explicit option

- Default (`method=tfidf`): `score(q,d) = Σ_{t∈q∩d} tf(t,d) · idf(t)` with
  `tf(t,d) = 1 + ln f(t,d)` and `idf(t) = ln(1 + N/df(t))`. This reproduces
  reference § 5 exactly (±0.000001) and honors ADR 004 unchanged.
- Option (`cosine=True`): true cosine similarity over tf-idf vectors,
  `score(q,d) = Σ_t w_q(t)·w_d(t) / (‖q‖·‖d‖)` where `w(t)` applies the same
  tf-idf formula on each side (query side: `f(t,q)` = occurrences of `t` in
  the query), and `‖d‖` is the **exact** norm over every indexed term of the
  document. v1 computes `‖d‖` by scanning the field dictionaries for the
  candidate documents (cost: O(vocabulary) postings reads per candidate,
  documented); caching per-doc norms in the segment format is parked.
  Hand-computed test values derive from the reference numbers, e.g.
  `cos(D1, Q1) = 1/√3` (arithmetic shown in the test).

### 2. BM25: ADR 004 verbatim, configurable

`idf(t) = ln((N − df + 0.5)/(df + 0.5) + 1)`, `B(d) = 1 − b + b·dl/avgdl`,
`S(t,d) = f·(k1+1)/(f + k1·B(d))`, `score = Σ idf·S`. Defaults `k1 = 1.5`,
`b = 0.75` (ADR 004); both configurable per call. Reference § 6 must match
to ±0.000001.

### 3. Per-field decomposition and BM25F

The index is per-field (ADR 008), so scoring decomposes per field:

- `bm25` = Σ over fields of unit-weight per-field BM25 components; each
  component uses **field-local** `df`, `dl`, `avgdl` (from the index read
  API), and the **global** live-document count `N`. On a single-field
  corpus (the reference example) this reduces exactly to § 6.
- `bm25f` = the same components scaled by field weights `W_f` from the
  typed config (defaults: title 2.0, headings 1.5, body 1.0, url 0.5,
  metadata 0.5 — design choices, documented as such). A term absent from a
  field contributes 0 there.
- Property test: `bm25f` with `W_body = 1` and all other weights 0 equals
  plain `bm25` on any corpus.
- Full Robertson–Zaragoza BM25F (its own per-field normalization and
  document-level pivot) is **parked**; the brief asks for "BM25F-style",
  and this is the simpler defensible option.

### 4. Proximity / slop: order-preserving gap-deviation cost

Phrase queries consume the analyzed query stream (same analyzer as
indexing), whose positions keep stop-word gaps (ADR 008). For phrase terms
`t_0..t_{m−1}` at query positions `q_0..q_{m−1}` and document positions
`p_0..p_{m−1}` (one occurrence per term, query order preserved):

```
cost = Σ_{i=0}^{m−2} | (p_{i+1} − p_i) − (q_{i+1} − q_i) |
match iff cost ≤ slop
```

- `slop = 0` (exact phrase) forces `Δp == Δq` for every consecutive pair —
  relative gaps must match the query stream exactly, gaps included on both
  sides. Worked example (standard analyzer, `the` a stop word): query
  `cat the sat` analyzes to `cat@0, sat@2` (gap 2); text `cat the sat`
  indexes `cat@0, sat@2` (gap 2) → cost 0 → match; text `cat sat` indexes
  `cat@0, sat@1` (gap 1) → cost 1 → **no** match. Symmetrically, query
  `cat sat` (gap 1) matches text `cat sat` but not `cat the sat`. Gaps on
  both sides are what make stop-word-aware phrase matching precise.
- Slop counts total absolute deviation, so `"a b"~5` allows the two terms
  to drift up to 5 positions from exact adjacency (either direction).
- Rejected: Lucene minimum-moves slop (allows term reordering and
  asymmetric costs) — more complex to hand-compute and test; parked.
- Phrase matching enumerates candidate occurrences with window pruning
  (cost grows with per-term tf, documented); exhaustive over occurrences,
  never heuristic.

## Alternatives Considered

- **Cosine as the TF-IDF default**: contradicts ADR 004 and the binding
  reference table; rejected (offered as the explicit option instead).
- **Pooled single-field BM25**: the index has no pooled field; per-field
  decomposition with unit weights is the faithful analogue and reduces to
  the reference numbers.
- **Full BM25F normalization**: parked (see above).
- **Lucene-style slop**: parked (see above).

## Consequences

- **Positive**: every formula is hand-computable and pinned by tests
  against the reference example; BM25F and proximity semantics are simple
  enough to explain and verify; no ambiguity left for implementers.
- **Negative**: cosine's exact norms cost O(vocabulary) scans per candidate
  in v1 (parked: norm caching); slop semantics differ from Lucene's
  (documented, parked alternative).

## Correction note (chunk 3, appended 2026-12-18)

Two arithmetic/wording errors found while pinning chunk-3 tests. The
decisions themselves are unaffected; `docs/algorithms/tfidf.md` and
`docs/algorithms/bm25.md` carry the corrected statements.

1. **§ 1 cosine example is wrong.** `cos(D1, Q1) = 1/√3 ≈ 0.577350`
   assumed D1's other terms (`sat`, `mat`) have `df = 3` like `cat`; they
   have `df = 1` (`idf = ln 6`), so `‖D1‖ = sqrt(ln(8/3)² + 2·ln(6)²) =
   2.717136`, not `0.980829·√3`. Correct value:
   `cos(D1, Q1) = ln(8/3)/2.717136 ≈ 0.360979` (and `cos(D3, Q1) ≈
   0.604879`). The decision — ADR 004 sum as default, cosine as the
   explicit option — stands; the context paragraph's contrast
   (0.980829 vs 0.577350) was illustrative of the *ambiguity*, not a
   pinned value. The corrected hand values are pinned in
   `tests/test_ranking_tfidf.py`.
2. **§ 3 property wording is too strong.** "`bm25f` with `W_body = 1` and
   all other weights 0 equals plain `bm25` on any corpus" is false when a
   term occurs outside the body (plain `bm25` weights every field with 1;
   the zeroed config weights them 0). Corrected properties, both pinned
   by tests: uniform weights (`W_f = 1` for all fields) equal plain
   `bm25` on any corpus; `W_body = 1` with all others 0 equals plain
   `bm25` on body-qualified query terms.
3. **Component scheme made explicit** (implied by § 1/§ 3, now stated):
   TF-IDF and BM25 components are indexed by **(term, field)** pairs —
   an unfielded query term scores in every field the document has it in,
   with field-local `df`/`dl`/`avgdl` and the global `N`.