# Current Phase: Phase 4 — Lexical Retrieval and Ranking

Previous phase: Phase 3 (complete, tagged `phase-3`). See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 4: Search and ranking" plus Habib's
Phase 4 brief. **Retrieval and scoring only.** Evaluation metrics (NDCG,
MAP, MRR) are Phase 5; the API, query suggestions and UI are Phase 6;
embeddings are Phase 7 — nothing from those phases goes in the code.

## Goal

Turn the Phase 3 index into a search engine: a typed query language
(AND/OR/NOT, parentheses, exact phrases, `field:term`, proximity `"a b"~5`)
parsed by a from-scratch lexer/parser; a Boolean evaluator over postings
that uses the segment skip pointers for intersections and positions for
phrase/proximity matching; TF-IDF (cosine option), BM25 with configurable
`k1`/`b`, and field-weighted BM25F; named ranking signals with all weights
in a typed config; heap-based top-K; explain mode whose breakdown sums
exactly to the final score; and one clean retrieval interface
`search(query, method, params, k)` for Phases 5 and 6 to consume.

## Design decisions (locked in ADR 010 / ADR 011, committed before code)

- **TF-IDF default** = the ADR 004 sum (`Σ tf_sublinear · idf` over query
  terms), because `docs/reference-example.md` § 5.3 is the binding source
  of truth and defines exactly that; **cosine similarity** ships as an
  explicit option (`cosine=True`) with exact document norms.
- **BM25** = ADR 004 formulations verbatim (IDF with the +1 floor),
  defaults `k1 = 1.5`, `b = 0.75`, both configurable.
- **BM25F** = per-field BM25 components scaled by field weights
  `W_f` (field-local df/dl/avgdl, global N); full Robertson–Zaragoza
  BM25F normalization parked.
- **Proximity/slop** = order-preserving gap-deviation cost
  `Σ |Δp − Δq| ≤ slop`; exact phrase = slop 0 (relative gaps must match
  the analyzed query stream, gaps included per ADR 008); Lucene
  minimum-moves slop with reordering parked.
- **Scoring methods** `boolean | tfidf | bm25 | bm25f`; deterministic
  ranking (score desc, doc UUID asc); Boolean method returns UUID order,
  no scores.
- **Signals** (title match, phrase bonus, URL match, freshness) are named,
  independently weighted features in a frozen `RankingConfig`; freshness
  timestamps are injected by the caller (the retrieval core stays
  store-agnostic); final score = base + Σ signals and the explanation's
  components sum to it exactly (`math.fsum`, tested).
- **No external search/ranking libraries anywhere** — core or tests.
  Cross-validation of BM25/BM25F/TF-IDF uses an independent naive
  implementation written from `docs/algorithms/*.md` (the brief's
  test-only third-party permission is declined; AGENTS.md rule 1 bans
  rank_bm25 outright — recorded in ADR 011).

## Tasks (tests first for every item; small chunks, each committed+pushed)

- [ ] **Chunk 1 — query AST + parser** (`src/atlas/query/`): grammar for
      AND, OR, NOT, parentheses, `"exact phrases"`, `field:term`,
      `"a b"~5`; typed frozen-dataclass AST with canonical formatting;
      `QuerySyntaxError` with clear messages. Tests: precedence
      (NOT > AND > OR), nesting, implicit AND (juxtaposition — reference
      Q2 `cat dog`), field qualifiers, slop, malformed queries,
      round-trip `parse(format(parse(q))) == parse(q)`.
- [ ] **Chunk 2 — postings cursors + Boolean evaluator**
      (`src/atlas/retrieval/`): segment-level cursor that jumps via the
      skip table (`skip_to`), index-level ownership-filtered merge cursor;
      AND/OR/NOT evaluation; phrase/proximity matching over positions with
      the ADR 010 cost; query terms go through the *same* analyzer as
      indexing. Tests: reference-example phrase cases (including stop-word
      gaps with the standard analyzer), skip-based AND == naive set
      intersection over seeded random corpora, cursor skip counters prove
      skips are used.
- [ ] **Chunk 3 — TF-IDF + BM25 + BM25F** (`src/atlas/ranking/`,
      `docs/algorithms/tfidf.md`, `docs/algorithms/bm25.md`): exact
      formulas and normalization choices documented; reference § 5/§ 6
      scores matched to ±0.000001; k1/b configurable; BM25F field weights;
      independent naive cross-check test (stated: no external library).
- [ ] **Chunk 4 — signals, explain, top-K, retrieval interface**
      (`src/atlas/ranking/`, `src/atlas/retrieval/engine.py`): named
      configurable signals (title match, phrase bonus, URL match,
      freshness) with weights in `RankingConfig`; heap top-K with
      deterministic tie-break; `Explanation` whose components sum exactly
      to the score (tested); `search(index, query, method, params, k)`
      returning ranked results with optional explanations; all four
      methods end-to-end.
- [ ] **Stretch — WAND** (only if everything above is done and green):
      dynamic pruning top-K with a test proving identical top-K results to
      exhaustive scoring; otherwise it stays parked.
- [ ] **Gate docs**: `docs/how-it-works/phase-4-retrieval-and-ranking.md`
      (plain language + 3 questions), CHANGELOG entry, exit-gate evidence
      with real command output, CI green, propose tag `phase-4`.

## Out of scope (parking lot)

- Evaluation metrics (NDCG/MAP/MRR/precision/recall) → Phase 5.
- API endpoints, query suggestions, UI → Phase 6.
- Embeddings/hybrid → Phase 7.
- WAND/Block-Max, full BM25F normalization, Lucene minimum-moves slop,
  per-doc norm caching → parking lot (see `docs/parking-lot.md`).

## Progress Evidence

(filled per chunk below)

## Exit Gate

- [ ] Parser: precedence, nesting, malformed queries with clear errors,
      round-trip printing all tested; reference Q2 (`cat dog`) parses to
      AND semantics.
- [ ] Boolean evaluator: reference phrase cases pass (stop-word gaps with
      the standard analyzer); skip-pointer AND == naive intersection over
      seeded corpora; skip usage proven (counters), not assumed.
- [ ] TF-IDF matches `docs/reference-example.md` § 5 to ±0.000001; cosine
      option documented (`docs/algorithms/tfidf.md`) and tested.
- [ ] BM25 matches § 6 to ±0.000001 with configurable k1/b; BM25F
      documented (`docs/algorithms/bm25.md`), reduces to BM25 when only
      body is weighted, cross-checked against an independent naive
      implementation (no external libraries anywhere).
- [ ] Signals: each of title/phrase/url/freshness tested in isolation and
      through the engine; weights live in the typed config.
- [ ] Explain: every result's breakdown sums exactly to its final score
      (tested); top-K via heap with deterministic tie-break tested.
- [ ] `search()` interface: all four methods, k, params, explanations —
      end-to-end tested; deterministic across runs.
- [ ] All tests pass; `ruff` and `mypy --strict` clean; CI green on the
      final push; evidence recorded here.