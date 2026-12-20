# Phase 6, in plain language: search you can see inside

Phases 1-5 built a search engine with no surface: an index, a
ranker, and an evaluator, all driven from Python. Phase 6 gives it
a face without changing its brain. A typed REST API (Part A) serves
every datum the new UI shows; a Next.js frontend (Part B) renders
only what that API returns. The design identity is the "glass
box" (PLAN 2.1): instead of hiding the machinery, every screen
shows it - how your query was understood, why each document
ranked where it did, and the real latency the search took.

## The API is the contract, nothing else exists

`src/atlas/api/` is a thin FastAPI layer: routes read services,
call the engine, and shape typed Pydantic responses (ADR 014).
Every non-2xx response uses one shape, `{detail, code}`, with
stable codes (`invalid_query`, `not_found`, `validation_error`,
`internal_error`) - the UI renders the backend's own words in its
error states. Hard limits are honest 422s, not silent clamps:
512-char queries, page_size <= 50, and the result window
`page * page_size <= 1000`. OpenAPI docs come free from the
schemas, and a coverage-guard test enumerates endpoints *from the
OpenAPI document* and fails if any endpoint lacks contract tests
(starlette 1.x hides included-router routes from `app.routes`, so
the schema is the only reliable list).

## Query processing: helpful, optional, and always visible

Before a plain word-run reaches the parser, `atlas.query` may
rewrite it (ADR 015) - and every change is reported back in the
`query` anatomy object on each search response:

- **Spelling correction** against the index vocabulary with a
  BK-tree metric index, keyed by stem. A stem that is not an index
  term is replaced by its nearest known neighbour within edit
  distance 2: `observatry` searches as `observatori`, and the
  anatomy says so.
- **Synonym expansion** from a configurable JSON file: variants
  are stemmed and OR-joined into the effective query, listed in
  the anatomy so the UI can offer each one for removal.
- **Autocomplete** merges term-trie completions (weight =
  document frequency) with popular past queries (weight = count),
  deterministically sorted.

Each stage is independently toggleable in settings, and explicit
boolean syntax (`"..."`, `AND/OR/NOT`, field prefixes) bypasses
processing entirely: power users get exactly the query they typed.
The UI exploits that for undo - removing a correction or an
expansion rebuilds an explicit OR query from the anatomy, which
the backend then searches verbatim. Undoing `observatry` searches
the raw misspelling and honestly returns zero results.

Snippets are sliced from the analyzer-normalized body at the
densest cluster of hits, with exact character ranges (the API
emits plain text; the UI wraps ranges in `<mark>`), honest
truncation flags, and a dedicated messy-document test set. A
missing body file yields `snippet: null` - reported, never faked.

## Filters before ranking, cache after ranking

Filters (domain, date range, content kind, language) run on the
candidate set *before* scoring (ADR 016), through an additive
engine surface (`matched_documents()` + `search(candidates=...)`),
so `total` is the true post-filter count and scores cannot be
distorted by filtering. The in-process LRU cache (256 entries)
stores a ranking snapshot keyed by the full request plus the
index manifest version - any commit invalidates it. A cache hit
re-renders cards and snippets from the live document store, so a
hit's `took_ms` honestly measures the rebuild (on the fixture
corpus, hits measured p50 9.68 ms vs cold-miss p50 7.04 ms - the
"cache" is not free, and the number says so). Measured at
fixture scale (28 docs, in-process): search p95 13.38 ms cold,
autocomplete p95 4.78 ms, document fetch p95 6.25 ms. These are
fixture numbers, recorded by the latency smoke test with generous
regression bounds - not SciFact-scale benchmarks.

## The frontend: tokens first, numbers never invented

`/frontend` is Next.js + TypeScript + Tailwind, hand-scaffolded
deterministically (ADR 017). The visual system is one CSS file of
design tokens (`app/tokens.css`): graphite dark and warm paper
light, both first-class; system font stacks (sans UI, monospace
scores - zero network fonts); and ONE electric-teal accent
reserved for relevance - highlights, the active score bar, the
focus ring - with a darker light-theme variant so accent text
still passes WCAG AA. Tailwind utilities map onto the tokens via
`@theme inline`, so flipping `[data-theme]` re-themes the app at
runtime; the choice persists in localStorage over the OS default.

Three screens consume only `/api/v1` (typed client in
`lib/api.ts`, mirroring the Pydantic schemas 1:1): Home (centered
search with accessible combobox autocomplete, live stat chips
from `/index/stats`, method-tagged example queries), Results
(cards with highlights and score fingerprints, the anatomy strip
with removable expansions and typo undo, mode selector, filters,
pagination, and the X-ray expansion showing the real explain
breakdown - `telescop@body 2.4288 + title_match 0.5000` is the
2.9288 on the card), and Document (metadata, body with searched
terms highlighted, lexical similar documents - labelled lexical,
because embeddings are Phase 7). Keyboard-first throughout: `/`
focuses search, `j`/`k` browse results, `x` toggles the X-ray,
Cmd/Ctrl+K opens a command palette. Reduced motion collapses
every animation via one global rule.

What is deliberately absent (parking lot): the index
constellation (needs Phase 7 embeddings), Compare view, Search
Lab, pipeline theater, and any admin UI.

## Running it

`make dev` starts both halves (sample backend over the fixture
corpus + frontend); `make sample-data` builds a persistent
sample stack under `data/sample/`; `make test` / `pytest` run
the Python suite (845 passed, 4 Postgres-integration skipped
locally); `npm run test:e2e` in `frontend/` runs 12 Playwright
tests against the real stack and regenerates the screenshots in
`docs/screenshots/`. CORS origins and the API base URL are
environment settings (`.env.example`) - the backend's default
allows only `http://localhost:3000`.

## Review questions

1. A cache hit re-renders snippets from the live store instead of
   replaying the cached response body. What could go stale if the
   whole response were cached verbatim, and why does the hit's
   `took_ms` deliberately include the re-render?
2. Typing `observatry` returns results for `observatori`, and the
   "search instead for observatry" link searches the raw term and
   finds nothing. Trace both paths through the query-processing
   pipeline and the explicit-syntax bypass: what exactly decides
   which path a query takes, and why is the zero result the
   *correct* outcome of the undo?
3. Filters are applied to the candidate set before ranking rather
   than to the top-k afterwards. Spell out two distinct ways
   post-filtering would lie to the user (think about `total`,
   page 2, and scores), and how the candidates-based design
   avoids each.
