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

- [x] **Chunk 1 — query AST + parser** (`src/atlas/query/`): grammar for
      AND, OR, NOT, parentheses, `"exact phrases"`, `field:term`,
      `"a b"~5`; typed frozen-dataclass AST with canonical formatting;
      `QuerySyntaxError` with clear messages. Tests: precedence
      (NOT > AND > OR), nesting, implicit AND (juxtaposition — reference
      Q2 `cat dog`), field qualifiers, slop, malformed queries,
      round-trip `parse(format(parse(q))) == parse(q)`.
- [x] **Chunk 2 — postings cursors + Boolean evaluator**
      (`src/atlas/retrieval/`): segment-level cursor that jumps via the
      skip table (`skip_to`), index-level ownership-filtered merge cursor;
      AND/OR/NOT evaluation; phrase/proximity matching over positions with
      the ADR 010 cost; query terms go through the *same* analyzer as
      indexing. Tests: reference-example phrase cases (including stop-word
      gaps with the standard analyzer), skip-based AND == naive set
      intersection over seeded random corpora, cursor skip counters prove
      skips are used.
- [x] **Chunk 3 — TF-IDF + BM25 + BM25F** (`src/atlas/ranking/`,
      `docs/algorithms/tfidf.md`, `docs/algorithms/bm25.md`): exact
      formulas and normalization choices documented; reference § 5/§ 6
      scores matched to ±0.000001; k1/b configurable; BM25F field weights;
      independent naive cross-check test (stated: no external library).
- [x] **Chunk 4 — signals, explain, top-K, retrieval interface**
      (`src/atlas/ranking/`, `src/atlas/retrieval/engine.py`): named
      configurable signals (title match, phrase bonus, URL match,
      freshness) with weights in `RankingConfig`; heap top-K with
      deterministic tie-break; `Explanation` whose components sum exactly
      to the score (tested); `search(index, query, method, params, k)`
      returning ranked results with optional explanations; all four
      methods end-to-end.
- [x] **Stretch — WAND** (only if everything above is done and green):
      dynamic pruning top-K with a test proving identical top-K results to
      exhaustive scoring; otherwise it stays parked. Condition met
      (chunks 1-4 committed and green), so it was implemented.
- [x] **Gate docs**: `docs/how-it-works/phase-4-retrieval-and-ranking.md`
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

### Chunk 1 — query AST + parser (commit `b791b21`)

- `tests/test_query_parser.py`: 59 tests — precedence (NOT > AND > OR),
  nesting, flattening, implicit AND, field qualifiers, slop, case
  sensitivity, malformed queries (named problems + source positions,
  unclosed groups report the opening paren), canonical formatting,
  round-trip corpus, frozen/hashable nodes.
- `pytest`: 457 passed + 4 skipped (integration) at that commit;
  `ruff check` / `ruff format --check` / `mypy --strict` clean.

### Chunk 2 — postings cursors + Boolean evaluator

- `tests/test_retrieval_boolean.py`: 26 tests — reference Q1/Q2 sets,
  AND/OR/NOT with grouping, stop-word-only terms match nothing, reference
  phrase cases on the compact-position analyzer (incl. the reversed-order
  cost pinning ADR 010 § 4: `"cat dog"~3` matches D2, `~2` does not),
  stop-word gaps on the standard analyzer (ADR 008 pre-filter positions:
  `"cat the sat"` == `"cat bird sat"` gap-wise), TF picks the best
  occurrence pair, field-qualified terms/phrases, `phrase_matches` pure
  cost function, skip counters prove groups are jumped (300-doc corpus,
  `skip_to` mid-block: 1 group skipped, 173/300 entries decoded),
  owned-cursor merge in UUID order across shadowing, tombstones, phrase
  positions taken from the winning segment only, and skip-based AND ==
  naive intersection over a seeded 120-doc two-segment corpus.
- Bugs found and fixed by the tests (recorded in ADR 011 § 6): sparse
  skip targets exhausted segment cursors instead of positioning by
  insertion ordinal; the owned merge needed per-cursor (segment position)
  ownership, not a global liveness predicate.
- `pytest`: **483 passed + 4 skipped** (integration needs Docker PG);
  `ruff check` + `ruff format --check` clean (81 files);
  `mypy --strict` clean (81 files).

### Chunk 3 — TF-IDF + BM25 + BM25F

- `src/atlas/ranking/`: `scoring.py` (`ScoringTerm`, `TermContribution`,
  `DocumentScore` with `score = fsum(contributions)`, per-query
  `PostingCache`), `tfidf.py` (ADR 004 sum default + `cosine=True` option
  over exact (term, field) tf-idf vectors), `bm25.py` (ADR 004 verbatim,
  `BM25Config(k1, b)`, field-local df/dl/avgdl, global N), `bm25f.py`
  (typed `FieldWeights`, defaults 2.0/1.5/1.0/0.5/0.5, subclasses
  `BM25Ranker`).
- `tests/test_ranking_tfidf.py` + `test_ranking_bm25.py` +
  `test_ranking_bm25f.py`: **37 tests** — reference § 5 (Q1
  0.980829/0.980829/1.660688, Q2 2.772589) and § 6 (0.569127/0.569127/
  0.728663, 2.032916) reproduced to ±1e-6; hand-pinned cosine values
  (cos(D1,Q1) = 0.360979, cos(D3,Q1) = 0.604879, multi-field 0.763543);
  idf floor at df = N (0.087011 > 0); k1 = 0 ⇒ Σ idf; b = 0 removes
  length norm; custom k1/b hand values (0.560996); avgdl excludes
  field-less docs; BM25F hand example (1.544835); unit-weights == plain
  BM25 and body-zeroed == body-restricted BM25 on a seeded 60-doc
  multi-field corpus (two commits, shadow re-add, tombstone); engine ==
  independent naive implementations (written from
  `docs/algorithms/*.md`, no external library) to 1e-9.
- `docs/algorithms/tfidf.md` + `docs/algorithms/bm25.md`: exact formulas,
  normalization choices, worked reference + multi-field examples.
- **ADR 010 correction note appended** (body untouched): the § 1 cosine
  example arithmetic was wrong (1/√3 → 0.360979; D1's other terms have
  df = 1, not 3) and the § 3 property wording was too strong (uniform
  weights == plain BM25 on any corpus; body-zeroed == body-restricted);
  (term, field) component scheme stated explicitly.
- `pytest`: **520 passed + 4 skipped**; `ruff check` + `format` clean
  (88 files); `mypy --strict` clean (88 files).

### Chunk 4 — signals, explain, top-K, retrieval interface

- `src/atlas/ranking/`: `config.py` (typed `RankingConfig`, validated in
  `__post_init__` MergePolicy-style: weights >= 0, halflife > 0,
  k1 >= 0, b in [0,1]), `explain.py` (`ScoreComponent`/`Explanation`,
  `total = math.fsum(components)` by definition), `signals.py`
  (`SignalComputer`: title_match / url_match term fractions, phrase_bonus
  for slop-0 phrases via the evaluator's own matcher, freshness
  `W * 0.5 ** (age/halflife)` with caller-injected timestamps and age
  clamped at 0; only fired signals become components).
- `src/atlas/retrieval/engine.py`: `search(index, query, method, *, k,
  config, analyzer, timestamps, now, explain)` + `top_k` (heap via
  `heapq.nsmallest` over `(-score, doc)`); boolean method = doc-UUID
  order, score 0.0; scored methods = whole-AST Boolean candidates, base
  scores identical to the chunk-3 rankers, signals added on top; the
  result score *is* the fsum of its components with or without an
  attached explanation.
- `tests/test_ranking_signals.py` + `tests/test_retrieval_engine.py`:
  **42 tests** — hand-valued signals in isolation, config validation,
  explain sums exactly for every scored method, score-includes-signals
  without explanation, title/phrase/freshness end-to-end deltas exact
  to 1e-12, heap top-K == full sort on the seeded 60-doc corpus,
  UUID tie-break, `QuerySyntaxError`/`ValueError` propagation,
  stop-word-only and no-match queries empty.
- **ADR 011 § 4 amended** (chunk-4 fix): `heapq.nlargest` over
  `(-score, doc)` selects the *smallest* score; the intended
  (score desc, UUID asc) order is `nsmallest` over the same key, pinned
  by the heap-vs-sort test.
- `pytest`: **562 passed + 4 skipped**; `ruff check` + `format` clean
  (94 files); `mypy --strict` clean (94 files).

### Stretch — WAND dynamic pruning

- `src/atlas/retrieval/wand.py`: classic WAND (Broder et al. 2003) over
  conjunctive unweighted BM25 — per-term upper bounds
  `U = idf * S(tf_max, B_min)` from the term's own postings, pivot walk
  over chunk-2 owned skip-aware cursors, `skip_to` for lagging cursors,
  exact `bm25_component` scoring at complete pivots, `fsum` in pair
  order (bit-identical to `BM25Ranker.score_all`). Pruning is exact:
  only documents whose upper-bound prefix is strictly below the k-th
  best score are dropped, so ties at the threshold survive for the
  UUID tie-break. Incomplete pivots advance past the document (a
  conjunctive candidate cannot form there) — the fix that prevents an
  infinite pivot loop. Scope v1: explicit (field, term) pairs, no
  signals; wiring under `search()` parked.
- `tests/test_retrieval_wand.py`: **38 tests** — identity with
  exhaustive scoring (same docs, same order, bit-identical scores) on
  the seeded 60-doc multi-field corpus (two commits, shadow re-add,
  tombstone) over 5 pair sets x 5 k values, custom k1/b, the reference
  corpus (cat AND and -> D3 alone), missing pair -> empty, duplicate
  pairs deduplicated, k <= 0 raises.
- `pytest`: **600 passed + 4 skipped**; `ruff check` + `format` clean
  (96 files); `mypy --strict` clean (96 files).

## Exit Gate

- [x] Parser: precedence, nesting, malformed queries with clear errors,
      round-trip printing all tested; reference Q2 (`cat dog`) parses to
      AND semantics. (`tests/test_query_parser.py`, 59 tests, chunk 1.)
- [x] Boolean evaluator: reference phrase cases pass (stop-word gaps with
      the standard analyzer); skip-pointer AND == naive intersection over
      seeded corpora; skip usage proven (counters), not assumed.
      (`tests/test_retrieval_boolean.py`, 26 tests, chunk 2.)
- [x] TF-IDF matches `docs/reference-example.md` § 5 to ±0.000001; cosine
      option documented (`docs/algorithms/tfidf.md`) and tested. (Chunk 3:
      Q1 0.980829/0.980829/1.660688, Q2 2.772589; cosine 0.360979/
      0.604879 pinned; ADR 010 correction note appended.)
- [x] BM25 matches § 6 to ±0.000001 with configurable k1/b; BM25F
      documented (`docs/algorithms/bm25.md`), cross-checked against an
      independent naive implementation (no external libraries anywhere).
      Reduction property as *corrected* in the ADR 010 note: uniform
      weights == plain BM25 on any corpus; body-only weights == plain
      BM25 on body-qualified terms (the original "any corpus" wording was
      false and is corrected, not silently tested around).
- [x] Signals: each of title/phrase/url/freshness tested in isolation and
      through the engine; weights live in the typed config.
      (`tests/test_ranking_signals.py` + engine end-to-end deltas exact
      to 1e-12, chunk 4.)
- [x] Explain: every result's breakdown sums exactly to its final score
      (tested, `fsum(components) == score` for every method); top-K via
      heap with deterministic UUID tie-break tested (heap == full sort).
- [x] `search()` interface: all four methods, k, config, explanations —
      end-to-end tested; deterministic across runs (UUID tie-break,
      same-process repeat identical).
- [x] All tests pass; `ruff` and `mypy --strict` clean; CI green on the
      final push; evidence recorded here.

### Gate verification evidence (real command output, 2026-12-18)

```text
> .\.venv\Scripts\ruff.exe format --check src tests
96 files already formatted
> .\.venv\Scripts\ruff.exe check src tests
All checks passed!
> .\.venv\Scripts\mypy.exe
Success: no issues found in 96 source files
> .\.venv\Scripts\python.exe -m pytest -q
600 passed, 4 skipped in 15.55s
```

(The 4 skips are the PostgreSQL integration tests, which require
`$env:ATLAS_INTEGRATION_DATABASE_URL` + the `atlas-postgres` container.)

CI on the final code push (`e975cb6`, WAND stretch): **success**
(run 50363918598, 58s; `gh run watch --exit-status` clean).

Stretch condition: chunks 1-4 committed, pushed and green before WAND
was started; WAND itself is covered by 38 exhaustive-identity tests.

Tag proposal: `phase-4` at the gate commit (created only after approval).