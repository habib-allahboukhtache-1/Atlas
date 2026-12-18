# ADR 011: Retrieval Interface, Ranking Signals, and Determinism Rules

## Context

Phase 4 must expose one clean retrieval surface for Phase 5 (evaluation)
and Phase 6 (API): `search(query, method, params, k)` returning ranked
results with optional explanations. It must also add ranking signals
(title match, phrase bonus, URL match, freshness) whose weights live in a
typed config, heap-based top-K, and an explain mode whose breakdown sums
to the final score. Several smaller ambiguities need locking so the
implementation stays deterministic and testable.

## Decision

### 1. Interface shape

```python
search(index, query, method, *, k=10, config=None, analyzer=None,
       timestamps=None, now=None, explain=False) -> list[SearchResult]
```

- `method`: enum `boolean | tfidf | bm25 | bm25f`.
- `boolean`: no scoring — matched documents in **doc-UUID order**,
  `score = 0.0`. Phase 5 consumes the ordering as a binary-relevance
  ranking.
- Scored methods: candidates = documents matching the **whole AST** under
  Boolean semantics (the same evaluator the `boolean` method uses); each
  candidate is scored; ranking is `(score desc, doc UUID asc)` — the UUID
  tie-break makes results deterministic under float ties.
- `params`: method-specific typed overrides (`SearchParams`), e.g.
  `cosine` for tfidf, `k1`/`b`/`field_weights` overrides; `None` fields
  fall back to the `RankingConfig`.
- `analyzer`: defaults to `query_analyzer()` (the same bundle as indexing —
  `index_analyzer() is query_analyzer()` is tested since Phase 2).
- `timestamps` / `now`: the freshness signal's inputs, injected by the
  caller (typically the document store). The retrieval core never imports
  the ingestion store; with no source provided, freshness contributes 0.
  `now` is injectable for deterministic tests.

### 2. Ranking signals

Each signal is a named feature with its own weight in the frozen
`RankingConfig` (dataclass, validated in `__post_init__`, same style as
`MergePolicy`):

| signal | definition | default weight |
| --- | --- | --- |
| `title_match` | `W · (query terms present in the doc's title) / (query terms)` | 0.5 |
| `phrase_bonus` | `W` per phrase node (slop 0) the document matches exactly | 0.5 |
| `url_match` | `W · (query terms present in the doc's url) / (query terms)` | 0.25 |
| `freshness` | `W · 0.5^(age_days / halflife_days)`, halflife default 30 days | 0.0 (off until a timestamp source is wired) |

Final score = base method score + Σ signal contributions. Weights ≥ 0;
`b ∈ [0, 1]`; `k1 ≥ 0`; halflife > 0 — all validated.

### 3. Explain mode

`Explanation` carries an ordered tuple of `ScoreComponent(name, value,
detail)`: one per scored (field, term) contribution and one per fired
signal. The result's `score` **is defined as** `math.fsum` of the component
values, so the breakdown sums to the score *exactly* (not approximately);
a test asserts `math.fsum(components) == result.score` for every result of
every method. `Explanation.render()` produces a human-readable breakdown
for Phase 6.

### 4. Top-K

`k` results via `heapq.nlargest` over the total-order key
`(-score, doc_uuid)` (heap-based selection; identical to a full sort's
first `k` — tested). `k ≤ 0` raises `ValueError`; `k ≥ len(candidates)`
returns everything.

*Fixed during implementation (chunk 4):* `nlargest` over `(-score, doc)`
selects the *largest* keys — the largest `-score`, i.e. the **smallest**
score. The intended total order (score descending, UUID ascending) is
`heapq.nsmallest` over the same key; the implementation uses `nsmallest`,
and the heap-vs-full-sort equivalence test pins it.

### 5. Query language surface

From-scratch lexer + recursive-descent parser (no external parser lib):

- Operators `AND`, `OR`, `NOT` are **uppercase keywords**; lowercase
  `and`/`or`/`not` are ordinary terms (Lucene convention).
- Juxtaposition is implicit AND: `cat dog` = `cat AND dog` (reference Q2).
- Precedence: `NOT` > `AND` > `OR`; parentheses group.
- `field:term` and `field:"phrase"` qualify a term or phrase (field names
  must exist in `atlas.indexing.fields`); `field:(...)` is rejected.
- `"a b"~N` attaches slop to a quoted phrase; `~` after anything else,
  non-numeric or negative slop → `QuerySyntaxError`.
- Stop-word-only terms analyze to nothing and match **no documents**
  (empty postings), they are not errors.
- AST nodes are frozen dataclasses with canonical `format()`;
  `parse(format(parse(q))) == parse(q)` is tested.

### 6. Skip pointers in intersection

AND intersection runs over **postings cursors**: a segment-level cursor
jumps via the block's skip table (`skip_to` seeks to the skip group at or
before the target ordinal and decodes forward), and an index-level cursor
merges owned per-segment cursors in doc order. The evaluator advances the
lagging cursor with `skip_to(leading.doc)`. Tests prove skips are actually
used (decode counters) and that results equal naive set intersection over
seeded random corpora.

Two semantics fixed during implementation (chunk 2):

- **Sparse skip targets.** A skip target need not exist in the segment
  being skipped — postings lists are sparse. `skip_to` therefore locates
  the target by *insertion ordinal* (bisect over the segment's UUID-sorted
  document records), not by exact membership: "first posting >= target"
  stays well-defined, and a target absent from the segment only exhausts
  that cursor when the segment truly has no postings at or after it.
  Treating absence as "exhaust" silently drops every later document of
  the segment from intersections.
- **Per-cursor ownership.** The merge takes `(segment position, cursor)`
  pairs and an index-level `winning_segment(doc)` predicate: the cursor
  of segment *i* emits document *d* only when *i* is *d*'s winning
  segment. A global "is live" predicate is not enough — a shadowed
  re-add is live, and its stale copy (with stale positions) would
  otherwise surface twice and corrupt phrase matching.

### 7. No external search/ranking libraries — anywhere

AGENTS.md rule 1 bans rank_bm25 and external search abstractions outright;
the Phase 4 brief permits one **in tests only** as a BM25 cross-check.
That permission is **declined**: instead, tests cross-validate BM25, BM25F
and TF-IDF against an independent naive implementation written directly
from the formulas in `docs/algorithms/*.md` (no shared code with the
production scorers, seeded random corpora). This keeps the dependency
surface at zero and the cross-check honest.

## Alternatives Considered

- **Boolean method with scores**: would blur the method boundary; UUID
  order is deterministic and enough for Phase 5. Rejected.
- **Pydantic for `RankingConfig`**: the project's pydantic system (ADR 003)
  targets app settings; an in-process frozen dataclass matches
  `MergePolicy`'s style and keeps retrieval dependency-free. Rejected.
- **Signals off by default**: makes two shipped features invisible; modest
  default weights (0.5/0.5/0.25/0.0) are documented and one config line
  away from zero. Rejected in favor of defaults-on.
- **rank_bm25 test cross-check**: declined (see decision 7).

## Consequences

- **Positive**: one deterministic, explained, heap-ranked surface for
  Phases 5/6; every number in an explanation is traceable to a term or a
  named signal; zero new dependencies.
- **Negative**: `title_match`/`url_match` fractions treat all query terms
  equally (idf-weighted variants parked); freshness needs a caller-wired
  timestamp source until Phase 6 connects the store.