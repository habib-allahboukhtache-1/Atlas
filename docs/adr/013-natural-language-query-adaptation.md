# ADR 013: Natural-language query adaptation for benchmark evaluation

- Status: accepted (2026-12-18, Phase 5)
- Context: Phase 5 chunk 6, first real SciFact run

## Problem

The first real `make eval` run produced NDCG@10 = 0.0000 for every
method with 288/300 query failures: `QuerySyntaxError: unexpected
character '.'`. SciFact queries are natural-language claims
("...white matter assessed in vivo by diffusion..."), but Phase 4
`search()` always parses its query string with the Phase 3 boolean
syntax parser, which accepts words, operators, phrases and
`field:term` - not punctuation. The committed fixture queries were
single words, so this gap only surfaced on real data. The failure was
*counted and reported*, never hidden - the framework did its job;
the retrieval-method layer was missing a piece.

## Decision

The four lexical methods registered in
`atlas.evaluation.methods` (Phase 5 code, not Phase 3/4 code) adapt a
raw benchmark query before calling `search()`:

1. run the query through the standard analyzer
   (`query_analyzer()` - the same bundle as indexing, ADR 007);
2. keep the surviving token texts (lowercased, stop-word-filtered,
   stemmed, punctuation gone by construction), **deduplicated in
   first-seen order**;
3. join them with ` OR ` and pass that string to `search()`.

Semantics this produces, per method:

- **candidates**: the union of documents containing any query term -
  the standard lexical candidate generation;
- **tfidf / bm25 / bm25f**: score = sum of per-term contributions of
  the query terms (duplicate terms would double-count one term, so
  dedup matters); ranking over the union is the usual query-likelihood
  behaviour of these models;
- **boolean**: matches over the union in doc-UUID order with score
  0.0 - an arbitrary order by design; the boolean baseline measures
  *recall of the union*, not ranking (recorded in the baseline report).

A query whose analyzed terms are empty (e.g. all stop words) raises
`ValueError` inside the method; the runner counts it as a per-query
failure, like any other error - honest, visible, never silent.

## Rejected alternatives

- **Extend the Phase 3 parser / Phase 4 `search()` to accept free
  text** (e.g. an `ast=` parameter or a "text mode"): touches two
  finished, tagged, tested phases for an evaluation concern; the
  parser's contract stays boolean-syntax-only. Phase isolation (AGENTS.md
  rule 7) wins; the adaptation lives in the Phase 5 layer that owns
  benchmark queries.
- **AND-join the analyzed terms**: maximum precision, near-zero recall
  - a 20-word claim would require a document to contain all 20 stemmed
  terms. Not a usable lexical baseline.
- **Quoting the whole claim as one phrase**: matches only documents
  containing the exact sentence - meaningless for abstracts.
- **Passing raw text and catching `QuerySyntaxError` in the runner**:
  hides the real gap and fails *every* punctuation-bearing query.

## Consequences

- Fixture-benchmark numbers change (the fixture queries were single
  words: `inverted` was one term before, now query adaptation applies
  uniformly). The CI quality floor and every recorded number were
  re-measured after this change; the floor update is recorded in
  `docs/CURRENT_PHASE.md` per the no-invented-numbers rule.
- Phase 7 semantic/hybrid methods register their own callables and see
  `MethodRequest.query` as the **raw** text - adaptation is a property
  of the lexical wrappers, not of the framework.
- One analyzer pass per query per method is cheap; measured overhead is
  in the latency percentiles the runner records.