# How Phase 0 Works: Foundations of Atlas

Phase 0 wrote **no search code** — deliberately. It built the machinery that
makes every later phase honest: rules, decisions, a reference corpus, and a
quality harness.

## The pieces

### 1. `AGENTS.md` — the rulebook
Eight non-negotiable rules (from-scratch core, tests first, no invented
numbers, no weakened tests, deterministic typed code, justified dependencies,
phase isolation, ADRs) plus the repeatable per-phase workflow.

### 2. `docs/CURRENT_PHASE.md` + `docs/parking-lot.md` — focus control
One file says what we are allowed to build right now; the parking lot catches
every tempting idea from later phases so it never derails the current one.

### 3. `docs/adr/` — decisions with receipts
Four Architecture Decision Records: language/runtime (001), benchmark corpus
(002), configuration system (003), and the exact TF-IDF/BM25 formulas (004).
Each records context, decision, alternatives and consequences, so six months
from now we know *why*, not just *what*.

### 4. `docs/reference-example.md` — the mathematical anchor
A 5-document toy corpus (`cat/dog/mat...`) with every intermediate value
hand-computed: token streams with positions, postings lists, document
frequencies, TF-IDF and BM25 scores for two queries, shown to 6 decimals.
Query Q2 (`cat dog`) deliberately matches only one document to pin down
Boolean AND semantics, and `cats`/`dogs` deliberately do *not* match to pin
down "no stemming yet".

`tests/test_reference_math.py` re-derives every pinned number from the raw
text using the ADR 004 formulas, at ±1e-6 tolerance. When Phase 4 implements
BM25 in the engine, it must reproduce these same numbers — that is the exit
gate for Phase 4, and it is already encoded as passing tests today.

> Real catch during Phase 0: the first draft of the reference doc claimed
> `dog` appeared in D3 when it did not. The tests failed, we fixed the *doc
> and corpus*, never the test. This is exactly the failure mode the
> hand-computed-example rule exists to catch.

### 5. Quality harness — `pyproject.toml`, `Makefile`, CI
- **ruff**: lint + format (line length 100, strict rule set).
- **mypy --strict**: every function in `src/` and `tests/` is fully typed.
- **pytest**: 18 tests, all passing; runs in CI (GitHub Actions) on every push.
- **Makefile**: `make install / lint / format / test`, with `eval`, `bench`,
  `demo` as honest placeholders (they say which phase delivers them).

### 6. `src/atlas/config.py` — one typed knob panel
A single `AtlasSettings` object (Pydantic) groups BM25 parameters, ranking
weights, storage paths and evaluation settings. Values come from env vars
(`ATLAS_BM25__K1=1.2`), validate at load time, and serialize to JSON so every
future evaluation report can record its exact configuration.

## Three questions you should be able to answer

1. Why does BM25's IDF use `ln((N − df + 0.5)/(df + 0.5) + 1)` instead of
   TF-IDF's `ln(1 + N/df)`, and what does the `+1` protect us from?
2. Walk through why D3 outranks D1 on the query `cat` under both BM25 and
   TF-IDF — which parts of the formulas are doing the work?
3. What would happen to the reference tests if someone added stemming to the
   analyzer, and why is that the *right* time for those tests to fail?
