# Phase 4, in plain language: from query text to ranked, explained results

Phase 3 built the index; Phase 4 is everything that happens **after** a
query string arrives. One entry point — `search(index, query, method, ...)`
— takes a query, parses it, matches it, scores it, applies ranking signals,
picks the top-K with a heap, and can return a breakdown that sums to the
score *exactly*. Every number shipped here traces back to a formula in
`docs/algorithms/*.md` or a named signal, and the hand-computed values in
`docs/reference-example.md` are reproduced to ±0.000001 by tests.

## The query becomes a tree, then a match set

`parse_query` is a from-scratch lexer + recursive-descent parser:
`AND`/`OR`/`NOT` (uppercase keywords only), implicit AND by juxtaposition,
parentheses, `field:term`, `"exact phrases"` with optional `~slop`. It
produces a frozen, hashable AST — and printing an AST re-parses to the
same tree (round-trip tested).

Matching runs over the Phase 3 postings. A term's query text goes through
the **same analyzer as indexing**, so stems and stop words can never drift
apart. AND intersects *postings cursors* that jump via the 128-entry skip
pointers (tests count the jumps — skips are proven used, not assumed);
phrases compare **positions**, using gaps left by stop-word removal, with
an order-preserving deviation cost for slop (ADR 010 § 4).

## Scoring: three formulas, one contract

- **TF-IDF** (default): the ADR 004 sum `(1 + ln tf) · ln(1 + N/df)` over
  (term, field) pairs; true cosine similarity is an explicit `cosine=True`
  option.
- **BM25**: `idf · S` with `idf = ln((N − df + 0.5)/(df + 0.5) + 1)` (the
  +1 floor keeps it positive even at df = N), `S = tf·(k1+1)/(tf + k1·B)`,
  `B = 1 − b + b·dl/avgdl`, defaults k1 = 1.5, b = 0.75 — all configurable.
  `df`, `dl` and `avgdl` are **field-local**; `N` is global.
- **BM25F**: the same components scaled by typed per-field weights
  (title 2.0, headings 1.5, body 1.0, url 0.5, metadata 0.5).

The shared contract: a score **is** `math.fsum` of its per-(term, field)
contributions. Tests cross-check every ranker against an independent naive
implementation written straight from `docs/algorithms/*.md` — no external
search or ranking library exists anywhere, in `src/` or in tests.

## Signals sit on top, by name and weight

Four signals, each with a weight in the typed `RankingConfig`: a
title-match fraction, a URL-match fraction, a per-phrase bonus (slop-0
phrases only, matched by the Boolean evaluator's own phrase code), and
freshness (`W · 0.5^(age/halflife)`, default weight 0 until a timestamp
source is wired — the retrieval core never imports the store; callers
inject `timestamps`/`now`). Only signals that actually fire become
components, so explanations never carry noise lines.

## Explain: the breakdown *is* the score

With `explain=True`, every result carries its `Explanation`: one line per
term contribution (`cat@body: tf=2 df=3 weight=1`) plus one per fired
signal. The invariant is exact, not approximate — the result's score is
*defined as* the `fsum` of those component values, and a test asserts
`fsum(components) == score` for every result of every method.

## Top-K: a heap, and a tie-break that cannot drift

Results rank by (score descending, **doc UUID ascending**) — the UUID
tie-break makes ordering deterministic even under float ties. Selection is
heap-based (`heapq.nsmallest` over `(-score, doc)`; the ADR's original
`nlargest` wording picked the *smallest* score and is corrected in ADR 011
§ 4), and a test proves the heap's output equals a full sort's first k.

## Stretch: WAND prunes without ever losing a result

For conjunctive BM25, `wand_top_k` walks the cursors in document order and
carries an **upper bound** per term. When the bounds accumulated so far
reach the k-th best score, everything before the crossing "pivot"
provably cannot enter the top-K and gets skipped with the skip pointers.
The pruning is exact — only documents whose bound is *strictly* below the
threshold drop — and 38 tests prove WAND's top-K equals exhaustive
scoring's: same documents, same order, **bit-identical scores**, on
seeded corpora with shadowed and tombstoned documents.

## Review questions

1. A query is `"cat sat" OR dog`. Explain what the matcher does for the
   phrase part (positions, stop-word gaps, slop cost) and why the query
   terms must go through the same analyzer as indexing.
2. Why does BM25's IDF use the `+1` floor, and what would happen at
   `df = N` without it? Why are `df`/`dl`/`avgdl` field-local while `N`
   is global?
3. With `explain=True`, a result shows `cat@body`, `title_match` and
   `phrase_bonus` lines. State the invariant connecting those lines to
   the result's score, and explain why the UUID tie-break matters for
   determinism when two documents score identically.