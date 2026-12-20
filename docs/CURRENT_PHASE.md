# Current Phase: Phase 6 — Search API, Query Processing and UI Skeleton

Previous phase: Phase 5 (complete, tagged `phase-5`). See CHANGELOG.md.

Scope source: `docs/PLAN.md` § "Phase 6" plus § 2 "The legendary UI/UX"
(sections 2.1, 2.2, 2.3, 2.6, 2.7) plus Habib's Phase 6 brief. **This
phase only.** No embeddings/vector/hybrid/rerank (Phase 7), no crawler
or workers (Phase 8), no analytics dashboard or admin UI (Phase 9 — no
admin endpoints).

## Goal

A usable search product on the lexical engine (release v0.1 per the
plan): a versioned REST API with OpenAPI docs, an optional/composable
query processing layer (spelling, synonyms, autocomplete), snippet
generation with real highlights, an in-process cache, metadata
filters, and a Next.js/TypeScript/Tailwind UI skeleton — home,
results, document page — built on a design-token system with the
"glass box" identity, keyboard-first interaction and AA accessibility.
Every number shown in the UI comes from the real API.

## Design decisions (locked in ADRs before code)

- **ADR 014**: FastAPI + uvicorn (HTTP is explicitly permitted by
  AGENTS.md rule 1; FastAPI gives typed Pydantic models + OpenAPI docs
  for free), versioned `/api/v1`, consistent error format
  `{detail, code}`, hard limits on query length and page size.
- **ADR 015**: query processing layer under `src/atlas/query/` —
  normalization, BK-tree spelling correction (against the index
  vocabulary), JSON-file synonyms/query expansion, term-trie
  autocomplete + in-process popular-query log. Every piece optional,
  configurable and independently tested; corrections/expansions are
  always visible in the response and removable.
- **ADR 016**: filters applied **before ranking** (exact, consistent):
  additive engine surface (`matched_documents`, `candidates=` on
  `search()`) so the existing behavior is untouched; pagination over
  the filtered candidate set with a true total. In-process LRU cache
  keyed by the full request, invalidated when the index version
  changes.
- **ADR 017**: frontend = Next.js (App Router) + TypeScript +
  Tailwind in `/frontend`, system font stacks (no network font
  dependency), Playwright for e2e; design tokens for dark + light
  themes, one accent color used only for relevance.

## Tasks (tests first; small chunks, each committed+pushed)

### Part A — backend (finished and committed before Part B starts)

- [x] **A0 — phase docs**: this file, ADR 014–017, parking-lot
      entries (constellation, compare view, Search Lab, admin,
      persistent query log, snippet casing).
- [x] **A1 — API skeleton** (`src/atlas/api/`): app factory with
      dependency injection (store + index from typed settings), CORS
      by env, global error handler emitting `{detail, code}`,
      `GET /api/v1/health`, `GET /api/v1/index/stats` (real index
      numbers only). Contract tests via TestClient.
- [x] **A2 — search endpoint**: `GET`/`POST /api/v1/search` (query,
      method boolean|tfidf|bm25|bm25f, page, page_size, explain),
      typed Pydantic request/response models, query-length and
      page-size limits, natural-language adaptation (ADR 013 rules),
      query-anatomy object (tokens, stems, phrases, corrections,
      expansions). Engine: additive `matched_documents()` +
      `candidates=` override (ADR 016, corrected from the original
      `allowed=` sketch).
- [x] **A3 — query processing** (`src/atlas/query/`): BK-tree
      spelling correction ("showing results for X", original kept),
      synonyms/expansion from a small configurable JSON file
      (visible + removable), term trie + in-process popular-query
      log; `GET /api/v1/suggestions`, `GET /api/v1/autocomplete`.
- [x] **A4 — snippets + highlighting** (`src/atlas/api/snippets.py`):
      best passage via token offsets (Phase 2 offset invariant),
      highlight ranges, multi-term + phrase matches, word-boundary
      truncation, HTML-safe output; dedicated messy-document test
      set.
- [x] **A5 — document endpoints**: `GET /api/v1/documents/{id}`
      (metadata + content), `GET /api/v1/documents/{id}/similar`
      (lexical: top document terms as a BM25 query, marked
      `"lexical": true`).
- [x] **A6 — cache + filters**: in-process LRU cache with
      index-version invalidation; filters (domain, date range,
      document type, language) applied consistently with ranking
      (ADR 016, amended: the cache stores the engine's ranking
      snapshot and re-renders cards/snippets from the live store on
      every hit, so A4 honesty holds on cache hits too).
- [x] **A7 — latency smoke test** (real numbers only, generous
      regression bound), full Part A check (ruff, mypy, pytest),
      checkpoint note here. Plus a contract-coverage guard: every
      `/api/v1` endpoint (enumerated from the OpenAPI schema) is
      pinned to the test module that covers it.

### Part B — frontend (`/frontend`, Next.js + TypeScript + Tailwind)

- [x] **B0 — scaffold + design system**: tokens (color, type,
      spacing, radius, motion) for dark AND light themes, glass-box
      identity (PLAN § 2.1/2.2), one accent for relevance only,
      sans for UI + monospace for scores/tokens.
- [x] **B1 — Home**: centered search field, live index stats from
      `/index/stats`, example queries.
- [x] **B2 — Results**: result cards (highlighted snippets, source,
      date), mode selector, filters panel, query-anatomy strip with
      removable expansions + typo undo, pagination, X-ray expansion
      showing the real explain breakdown.
- [x] **B3 — Document page**: metadata, content with highlighted
      query terms, similar documents.
- [x] **B4 — keyboard + a11y**: `/` focus, j/k, Enter, x (X-ray),
      Esc, Cmd/Ctrl+K palette; visible focus, AA contrast both
      themes, reduced-motion, screen-reader labels for score bars.
- [x] **B5 — Playwright e2e**: search, filter, X-ray, document,
      typo fix, keyboard navigation. Real runs, real screenshots in
      `docs/screenshots/`.
- [x] **B6 — dev setup**: one command for backend+frontend, CORS by
      env, sample-data load command; `make dev`.
- [x] **Gate docs**: how-it-works + 3 questions, CHANGELOG,
      exit-gate evidence with command output + Playwright results,
      screenshots, propose tag `phase-6` (= release v0.1).

## Out of scope (parking lot)

- Embeddings, hybrid, rerank → Phase 7. Crawler, workers → Phase 8.
  Analytics, admin endpoints/UI → Phase 9.
- Index constellation, Compare view, Search Lab, pipeline theater →
  parking lot (later phases per PLAN § 2.4).

## Progress Evidence

Each line: real commit, real test/lint state at that commit.

- A0 — phase docs (dee5bc8): CURRENT_PHASE rewrite, ADR 014-017,
  parking-lot entries. Suite state at A1: 710 passed, 4 skipped.
- A1 — API skeleton (368c004): app factory, `{detail, code}` errors,
  health + index/stats; ruff + mypy --strict clean (122 files),
  710 passed, 4 skipped.
- A2 — search endpoint (8378d2a): `matched_documents()` +
  `candidates=`, GET/POST /search, query anatomy, hard limits as 422s;
  API scores pinned EXACTLY to direct `search()` calls; ruff + mypy
  clean (126 files), 731 passed, 4 skipped.
- A3 — query processing (1c709b7): BK-tree
  spellcheck (validated vs hand-computed edit distances + brute-force
  oracle), term trie, in-process query log, JSON synonyms (two-pass
  pipeline: expansions never claim a variant the user already typed);
  `GET /suggestions` + `GET /autocomplete`; ruff + mypy --strict clean
  (135 files), 776 passed, 4 skipped.
- A4 — snippets + highlighting (this line ships in the A4 commit):
  `src/atlas/api/snippets.py` slices the densest hit window from the
  analyzer-normalized body (Phase 2 offset invariant:
  `normalized[start:end]` is the token), highlight ranges relative to
  the slice, honest truncation flags, word boundaries beat the budget;
  stems resolved through the engine's own analyzer path (never a
  re-stem of adaptation terms); missing/corrupt body -> `snippet: null`,
  never a 500. Dedicated messy set: HTML residue, tabs, composed
  accents, 400-char words, empty/stop-word-only bodies. ruff + mypy
  --strict clean (138 files), 807 passed, 4 skipped.
- A5 — document endpoints (this line ships in the A5 commit):
  `GET /documents/{id}` (real metadata row + cleaned body; missing
  content file -> honest `body: null`), `GET /documents/{id}/similar`
  (lexical only: top terms by (-frequency, term) from the token
  sidecar, OR-joined BM25 query, source excluded, `lexical: true`
  constant; no content at all -> honest empty list). Shared result
  shaping extracted to `src/atlas/api/rendering.py`. ruff + mypy
  --strict clean (141 files), 820 passed, 4 skipped.
- A6 — cache + filters (this line ships in the A6 commit):
  in-process LRU `SearchCache` keyed by the full request plus the
  index manifest version - a version change drops every entry;
  metadata filters (domain, date range, content type, language)
  intersect the candidate set before any scoring, so `total` is the
  true post-filter total and filtered scores are the engine's,
  unchanged (pinned exactly to direct `search()` calls). ADR 016
  amended same-day: the first cut cached the whole rendered response
  and served stale snippets when a body file was deleted without a
  re-index; the cache now stores the engine's ranking snapshot and
  re-renders cards/snippets from the live store on every hit, so the
  A4 honesty rule (missing/corrupt body -> `snippet: null`) holds on
  cache hits too. Also: ruff B008 `extend-immutable-calls` for
  `fastapi.Query` (sentinel factory, immutable by design - the
  `date | None = Query(...)` filter params were false positives).
  ruff + mypy --strict clean (144 files), 838 passed, 4 skipped.
- CI fix (found while watching the A6 run): CI had been failing on
  every push since A1, unnoticed - the API tests import
  `fastapi.testclient`, whose HTTP transport was never declared in
  pyproject; local runs passed only because a stray httpx sat in the
  venv. starlette >=1.11 prefers `httpx2` (the maintained
  continuation of httpx) and deprecates httpx, so the dev extra now
  declares `httpx2>=2.0`; the stray local httpx was uninstalled so
  local matches CI's clean install. Full suite after: 838 passed,
  4 skipped, zero warnings.
- Second CI finding (same investigation): with CI finally green, the
  test counts still did not match - CI collected 824 items vs 842
  locally. Cause: `test_evaluation_metrics.py` had a module-level
  `pytest.importorskip("ir_measures")`, and CI does not install the
  TEST-ONLY `crosscheck` extra - so the whole module skipped at
  collection, silently dropping all 18 metric tests from CI,
  including the 13 hand-computed reference-value tests (AGENTS.md
  rule 2). Fixed by moving the importorskip into the 5 tests that
  actually use ir_measures; verified by uninstalling ir_measures
  locally: 13 passed, 5 skipped (was: 0 collected, module skipped).
  Full suite unchanged: 838 passed, 4 skipped.
- A7 — latency smoke + contract-coverage guard (this line ships in
  the A7 commit). `tests/test_api_contract_coverage.py` enumerates
  endpoints from the OpenAPI schema (starlette >=1.11 nests included
  router routes under `_IncludedRouter`, so `app.routes` is not a
  reliable list) and pins every `/api/v1` endpoint to its contract
  test module - a new endpoint without tests fails the guard, and so
  does an endpoint missing from the OpenAPI docs.
  `tests/test_api_latency_smoke.py` measures real wall-clock
  latency through the ASGI app (in-process TestClient, no network
  hop) over the fixture stack, asserting only generous regression
  bounds (40-150x observed). Measured on the dev machine, fixture
  corpus (28 docs): search cold miss n=42 p50=7.04 / p95=13.38 /
  max=67.20 ms; search cache hit n=20 p50=9.68 / p95=15.04 /
  max=19.66 ms (hits re-render cards + snippets from the live store,
  so a hit is not free - and the cold sweep averages 42 queries of
  varying result sizes); autocomplete n=10 p50=3.99 / p95=4.78 /
  max=4.99 ms; document n=10 p50=4.44 / p95=6.24 / max=6.25 ms;
  similar n=5 p50=10.87 / p95=11.00 / max=11.02 ms; health n=20
  p50=3.60 / p95=6.34 / max=16.79 ms. These are fixture-scale
  numbers, NOT the SciFact-scale benchmark (that stays in the Phase
  5 harness). ruff + mypy --strict clean (146 files), 845 passed,
  4 skipped.
- B0 — frontend scaffold + design system (this line ships in the B0
  commit): `/frontend` hand-scaffolded per ADR 017 - Next 16.5.3
  (App Router) + React 19.3.1 + TypeScript 7.1.2 + Tailwind 4.3.5,
  exact-pinned, no interactive scaffolder. Design tokens live in
  `app/tokens.css` (graphite dark + paper light, both first-class;
  one electric-teal accent reserved for relevance, with a darker
  light-theme variant for AA text; system font stacks; radii; 120 ms
  motion) and map onto Tailwind utilities via `@theme inline`, so
  flipping `[data-theme]` re-themes everything at runtime. The `dark`
  variant is re-bound to the attribute (persisted choice beats OS
  preference); theme init is an inline pre-paint script. Global:
  accent focus ring, `<mark>` highlight wash, reduced-motion hammer,
  glass utility, skip link. Evidence: `npm install` clean (0
  vulnerabilities), `next build` succeeded, `tsc --noEmit` clean,
  compiled CSS verified to contain both palettes, the dark-variant
  binding, glass/backdrop-filter, the rise keyframes, reduced-motion
  and the focus ring. No invented numbers: the proof page shows no
  statistics until the API is wired in B1.
- B1 — Home (this line ships in the B1 commit): real Home screen
  replacing the B0 proof page - centered search field
  (`components/SearchField.tsx`, native GET form to `/search` +
  WAI-ARIA combobox autocomplete against `/api/v1/autocomplete`,
  abort-safe, failures never block searching), live stat chips
  (`components/StatChips.tsx`, documents / tokens indexed / segments
  from `/api/v1/index/stats`, honest loading + error states, no
  placeholder numbers), example queries tagged by method
  (`components/ExampleQueries.tsx`, verified against the fixture
  corpus incl. the misspelling that demos correction). Also fixes a
  B0 bug: the `glass` utility referenced `--atlas-edge` instead of
  `--atlas-surface-border`, silently dropping the border to
  `currentColor`. Evidence: `tsc --noEmit` clean, `next build`
  succeeded; live smoke against a real backend over the fixture
  stack (28 docs / 599 tokens / 1 segment shown from the API) and
  typing "observ" rendered real vocabulary completions; light +
  dark screenshots captured in-browser.
- B2 — Results (this line ships in the B2 commit): `/search` server
  page over the real `/api/v1/search` (always `explain=true` so the
  X-ray is instant). Result cards with `<mark>` highlights from the
  API's exact ranges, source/date/type/language meta, score +
  relative-to-top fingerprint bar (SR-labelled), honest
  null-snippet line. X-ray expands the real explain breakdown
  (component bars + detail strings). Mode selector (BM25/BM25F/
  TF-IDF/Boolean) and pagination are permalink links; filters
  (domain, date range, content kind, language) are a GET form
  applied server-side before ranking (ADR 016). Query-anatomy strip
  shows tokens->stems, phrases, corrections and expansions; typo
  undo and per-variant expansion removal rebuild an explicit query
  from the anatomy (contains OR, so the backend neither re-corrects
  nor re-expands - verified live: undoing "observatry" searched the
  raw term and honestly returned 0). Empty state offers alternate
  methods + clear-filters recovery; backend-down renders the real
  `{detail, code}` error. Also fixes the autocomplete dropdown
  opening on mount with an initial value. Evidence: `tsc` clean,
  `next build` clean (`/search` dynamic); live against the fixture
  backend - `telescope` SSR-renders 5 cards, X-ray on the top hit
  shows `telescop@body 2.4288 + title_match 0.5000 = 2.9288`
  (the card score), undo flow verified in-browser.
- B3 — Document page (this line ships in the B3 commit):
  `/documents/[id]` server page over `GET /documents/{id}` +
  `/similar`. Metadata panel (source, author, language, published,
  type, source system, extraction status, content hash, indexed
  date, headings); cleaned body with whole-word highlighting of
  the searched terms (`lib/highlight.ts`: term extraction from the
  effective query, stem-aware word matching - `telescop` marks
  "telescope") and a real match count; null body renders an honest
  unavailable message naming the extraction status. Similar
  documents reuse the result card, labelled lexical with the exact
  terms BM25 matched on; 404 renders the real `{detail, code}`.
  Evidence: `tsc` + build clean (`/documents/[id]` dynamic); live
  against the fixture backend, the keyhole document showed its
  body with 2 highlighted matches for `telescop` and a populated
  similar-documents section.
- B4 — keyboard + a11y (this line ships in the B4 commit):
  `components/KeyboardNav.tsx` mounted in the root layout - `/`
  focuses search from anywhere, `j`/`k` move through result cards
  (focus lands on the title link, so the accent ring shows where
  you are), `Enter` opens the focused result, `x` toggles its
  X-ray, `Esc` clears the selection; typing in fields is never
  hijacked. `components/CommandPalette.tsx` - Cmd/Ctrl+K dialog
  (role=dialog/aria-modal, listbox pattern, focus restored on
  close) with real commands: focus search, go home, switch
  BM25/BM25F/TF-IDF/Boolean (rebuilds the current /search URL),
  toggle theme (clicks the real header toggle). Search input
  carries `aria-keyshortcuts="/"`; a shortcut hint line sits under
  the results search field. AA contrast comes from the B0 token
  discipline (muted ink >= 4.5:1, accent-text only as text,
  accent graphics >= 3:1), reduced motion from the global hammer,
  SR labels on every score bar (B2). Evidence: `tsc` + build
  clean; live in-browser - `j` focused the first card's title,
  `x` opened its X-ray (`tf=2 df=5` detail present), Ctrl+K
  opened the palette and Esc closed it, `/` refocused
  `#atlas-search`. Lighthouse is not bundled in the desktop app
  (`browser.lighthouse` unsupported), so no Lighthouse score is
  claimed; B5 asserts the semantics via Playwright instead.
- B5 — Playwright e2e (this line ships in the B5 commit):
  `@playwright/test` 1.66.1 (exact-pinned), Chromium-only project,
  `playwright.config.ts` webServers spawn/reuse the sample backend
  (`scripts/sample_api.py`, committed here: builds the real fixture
  stack - SQLite + pipeline + rebuilt index - and serves
  `create_app()` injected) and the Next dev server. 12 tests in
  `frontend/e2e/`: home live stats (28 docs proves the real API
  path) + autocomplete + example-query navigation; search
  highlights, domain filter narrowing 5 -> 1 before ranking, mode
  re-rank, X-ray breakdown (`telescop@body` 2.4288 = card score
  minus title_match), typo undo to honest zero results; document
  page (metadata `scifact://fixture-26`, highlighted body,
  lexical similars); keyboard (j/k/x, Ctrl+K palette, `/`,
  typing never hijacked); screenshots spec capturing 5 PNGs into
  `docs/screenshots/` (home light + dark, results, X-ray,
  document). Evidence: first run 9 passed / 3 failed on my own
  selector bugs (accessible-name spacing, closed `<details>`
  filter, strict-mode text) - fixed the selectors, assertions at
  full strength; rerun **12 passed (21.1s)**. `tsc` clean;
  `scripts/sample_api.py` ruff + mypy --strict clean.
- B6 — dev setup (this line ships in the B6 commit): `make dev`
  runs the sample backend + frontend in one command (`dev-api` /
  `dev-frontend` split targets; `make demo` now aliases `dev`,
  retiring its Phase-3 placeholder text). `make sample-data`
  builds the persistent sample stack under `data/sample/`
  (git-ignored): `--build-only --sample-dir` was added to
  `scripts/sample_api.py`, building only when absent and reusing
  otherwise. CORS is by env (ADR 014): `.env.example` documents
  `ATLAS_API__CORS_ORIGINS` (JSON list, default
  `["http://localhost:3000"]` only) and `NEXT_PUBLIC_API_BASE`.
  Evidence: `tsc`/ruff/mypy clean on touched files; `make
  sample-data` built 28 docs and a second run reused them; env
  parsing verified (`load_settings()` returned the env list) and
  live preflight verified against the uvicorn factory - origin
  `http://localhost:3001` (env-set) got `200` +
  `access-control-allow-origin` echo, unlisted
  `http://evil.example` got `400` with no allow header; `make dev`
  from fully stopped servers brought up backend health ok
  (28 docs) + frontend HTTP 200.
- Gate — docs + final verification (this line ships in the gate
  commit): how-it-works note with 3 review questions, CHANGELOG
  Phase 6 entry, exit-gate evidence above. Full check: ruff
  clean (153 files), mypy --strict clean (146 files), pytest 845
  passed / 4 skipped, Playwright 12/12 (28.2s, config-spawned
  servers). Tag `phase-6` proposed, pending Habib's go.

## Part A checkpoint (backend complete)

Part A (chunks A0-A7) is complete and pushed. Full check at the A7
commit: `ruff check` clean, `ruff format --check` clean (146 files),
`mypy --strict` clean (146 files), `pytest` 845 passed / 4 skipped
(the 4 skips are the Postgres integration tests, which CI runs
against its service). CI is green at `13d523d` (first fully green
run since A0, after the httpx2 + importorskip fixes).

Delivered: versioned `/api/v1` REST API with typed Pydantic models
and `{detail, code}` errors (ADR 014); GET/POST search with four
methods, filters, pagination, explain (ADR 013/016); query
processing - BK-tree spelling, JSON synonyms, trie autocomplete +
popular queries (ADR 015); honest snippets + highlighting; document
and lexical-similar endpoints; LRU ranking-snapshot cache with
index-version invalidation; contract tests for every endpoint plus
the coverage guard; latency smoke with the real numbers above.

Next: Part B (frontend per ADR 017) in `/frontend`.

## Exit Gate

- [x] All endpoints return typed responses through `{detail, code}`
      errors; OpenAPI docs served; contract tests for every endpoint.
      (A1-A7; coverage guard enumerates from the OpenAPI schema.)
- [x] Spelling, synonyms, autocomplete each optional, configurable,
      independently tested; corrections/expansions visible and
      removable in responses. (A3 pipeline + B2 anatomy strip;
      undo verified live -> honest 0 results.)
- [x] Snippets: best passage, real highlight ranges, phrase handling,
      word-boundary truncation, HTML-safe; messy-document tests.
      (A4 + dedicated messy set.)
- [x] Filters applied before ranking with true totals; cache
      invalidates on index version change (tested). (A6;
      Playwright: domain filter narrows telescope 5 -> 1.)
- [x] UI: home/results/document screens, design tokens both themes,
      keyboard shortcuts, AA contrast, reduced-motion; Playwright
      suites green with real screenshots. (B0-B5; 12/12 Playwright,
      5 PNGs in `docs/screenshots/`.)
- [x] One command runs backend+frontend; sample-data command works
      from a clean clone. (B6: `make dev`, `make sample-data` -
      both executed from stopped servers; CORS-by-env preflight
      verified live.)
- [x] All tests pass; `ruff` + `mypy --strict` clean; CI green;
      evidence recorded here. (Gate run below.)

### Gate verification (recorded at Phase 6 completion)

- Python: `ruff check src tests scripts` clean; `ruff format
  --check` clean (153 files); `mypy` clean (146 files, strict);
  `pytest` **845 passed, 4 skipped** (Postgres integration; CI
  runs them against its service).
- Frontend: `tsc --noEmit` clean; `next build` clean (routes `/`,
  `/search`, `/documents/[id]`); Playwright **12 passed (28.2s)**
  with the config spawning both webServers from stopped ports
  (absolute-path fix after the first spawn attempt failed under
  cmd.exe - see CHANGELOG Fixed). Screenshots regenerated into
  `docs/screenshots/`.
- Dev: `make sample-data` built 28 docs (idempotent reuse);
  `make dev` from stopped servers -> backend health ok +
  frontend 200; CORS env: `localhost:3001` allowed (200 + echo),
  unlisted origin 400.
- Docs: how-it-works note
  (`docs/how-it-works/phase-6-search-api-and-ui.md`, 3 review
  questions), CHANGELOG Phase 6 entry, screenshots.
- Tag `phase-6` (= release v0.1) proposed to Habib at the gate;
  CI on the gate commit is the last check before tagging.