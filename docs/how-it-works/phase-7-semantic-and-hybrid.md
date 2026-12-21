# Phase 7, in plain language: meaning-based search, measured honestly

Phase 6 shipped lexical search you can see inside. Phase 7 adds the
other half of retrieval - *meaning* - without giving up the first
half: semantic search alone, hybrid search that fuses both, and an
optional cross-encoder reranker. Every piece runs locally on
open-source models (no paid APIs), and every claim in this document
is backed by a run recorded in `docs/benchmarks/phase7-semantic/`.

## Chunking: documents become passages (ADR 018)

A document is too coarse to embed as one vector - a 5,000-word page
averages away its best paragraph. `atlas.embeddings.chunking` splits
each cleaned body by headings first (located sequentially, so a
heading the loader normalized differently is skipped, never fatal),
then into 800-character windows with 120 characters of overlap,
snapped to word boundaries. Every chunk keeps its document ID, its
character offsets into the original text and its heading context -
`body[start:end]` is exactly the chunk text, pinned by tests - which
is what lets a semantic result show an honest snippet later.

## Embeddings behind a service (ADR 019)

`Embedder` is an interface: passages in, vectors out, plus metadata
(model name, dimension, version) that travels with every stored
vector. The default model is `all-MiniLM-L6-v2` (384-dim, CPU); any
Sentence Transformers model is one config string away. Versions are
derived from `(model, dim)`, vector collections are per version, so
re-embedding under a new model never breaks the old one - and builds
are resumable: deterministic point IDs mean an interrupted build
skips what already exists.

The hard rule for tests: **models are never downloaded in tests**.
A deterministic hashing fake stands in for every unit test, and
exactly one slow, environment-gated test loads the real model.

Measured CPU throughput on the SciFact corpus (5,183 documents,
this machine): at least 18.1 chunks/s at 400-char chunks (26,391
chunks) and 10.8 chunks/s at 800-char chunks (12,413 chunks). The
reranker measured 128.6 pairs/s. These numbers are why semantic
modes are honest about latency instead of pretending to be
instant.

## Vector storage with a correctness baseline (ADR 020)

`VectorStore` has two implementations that must agree: an exact
brute-force scan (the baseline) and Qdrant (the real store, added to
Docker Compose; tests run it in embedded local mode). Both apply the
same metadata filters as lexical search - domain, date range,
content kind, language, with the undated-never-matches-a-date rule -
*inside* the search, never as a post-hoc trim of an already
truncated list. The parity test pins Qdrant == brute force on the
same points, filters and thresholds.

## Fusion: combining two rankings that share no scale (ADR 021)

BM25 scores are unbounded; cosine similarities live in [-1, 1]. You
cannot add them. Reciprocal Rank Fusion refuses to try: each list
contributes `1/(k + rank)`, so only *positions* matter. The default
k is tuned on the train split (k = 10 won). Weighted score fusion -
each list min-max normalized, then weighted - ships as the
comparison method (`hybrid_weighted`). Chunks aggregate to
documents by best chunk (max-pooling), which is also the snippet the
card shows. The full formulas and a hand-computed example live in
`docs/algorithms/fusion.md`; every fused score decomposes into
components that sum exactly to what the UI displays.

## Reranking: an expensive second opinion, priced in

A cross-encoder reads (query, passage) together - much more accurate
per pair, far too slow per document. So it only rescopes the top N
fused results, and its measured latency is reported in the response
explanation rather than hidden. On this corpus it turned out **not**
to improve over plain hybrid (0.8436 vs 0.8444 NDCG@10) while
costing ~7x latency - an honest negative we report instead of
quietly dropping the method.

## The evaluation: same benchmark, same splits (docs/evaluation.md)

Semantic, hybrid, hybrid-rerank and hybrid-weighted registered in
the Phase 5 runner with no framework changes. Parameters (chunk
size, RRF k) were chosen on **train** only; final numbers come from
held-out **dev** (300 queries; SciFact's test split is unlabeled):

| method | NDCG@10 | MRR | MAP | P50/P95/P99 ms |
|---|---|---|---|---|
| bm25 | 0.8011 | 0.4794 | 0.7593 | 250.5/849.0/1240.1 |
| semantic | 0.8035 | 0.4797 | 0.7558 | 115.9/159.6/279.4 |
| hybrid | 0.8444 | 0.5114 | 0.8064 | 420.5/954.5/1352.3 |
| hybrid_rerank | 0.8436 | 0.5114 | 0.8068 | 3004.3/5953.4/9821.4 |
| hybrid_weighted | 0.8569 | 0.5211 | 0.8238 | 389.7/939.3/1260.7 |

Paired tests vs bm25: hybrid +0.0433 [+0.0213, +0.0667], p = 0.0005;
hybrid_rerank +0.0425, p = 0.025; semantic +0.0024, p = 0.9065
(not significant - reported as measured, not dropped).

## Where does each win

Classifying dev queries by type (deterministic heuristics in
`atlas.evaluation.query_types`: rare terms first, then question
shape/length, then keyword):

| query type | n | bm25 | semantic | hybrid_weighted |
|---|---|---|---|---|
| rare_terms | 115 | **0.9394** | 0.8906 | 0.9507 |
| natural_language | 100 | 0.7318 | 0.7839 | **0.8143** |
| ambiguous | 85 | 0.7039 | 0.7138 | **0.7857** |

Lexical wins where vocabulary is distinctive (rare terms), semantic
wins on full-sentence claims and ambiguous phrasing - the PLAN's exit
gate ("one class where lexical wins, one where semantic wins") is met
with real numbers, and the report lists concrete example queries for
both directions.

## The UI

The mode selector now offers Semantic, Hybrid and Hybrid + Rerank
next to the four lexical methods, with a pending hint naming the
stages that will run ("retrieving + fusing + reranking") and the
measured per-stage timings shown after the response. The Compare
view puts 2-3 methods side by side for the same query: connecting
lines join the same document across columns (accent when a document
is found by every method), and documents found by only one method
carry an "only here" badge. The X-ray labels every component with
the stage that produced it (bm25, semantic, rrf, rerank).

## Review questions

1. Hybrid search beats BM25 by +0.0433 NDCG@10 with p = 0.0005, but
   semantic alone is +0.0024 with p = 0.9065 - yet semantic wins on
   natural-language queries. Explain how both statements can be true
   at once (think about what the per-type table averages over) and
   what that implies about reporting only the overall mean.

2. The reranker scored *below* plain hybrid while costing ~7x the
   latency. Walk through the rerank@cross_encoder explain component:
   what is the delta, why does `fusion@rrf + delta` still equal the
   displayed score, and what would you change before concluding "the
   reranker does not help" for good?

3. `QdrantVectorStore` and `BruteForceVectorStore` must return the
   same top-K. Which parts of the search semantics could silently
   diverge between an exact scan and Qdrant (filters? tie ordering?
   score computation?), and how does the parity test guard each of
   them?
