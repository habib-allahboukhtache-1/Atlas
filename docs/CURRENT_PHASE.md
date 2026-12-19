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
- [ ] **A7 — latency smoke test** (real numbers only, generous
      regression bound), full Part A check (ruff, mypy, pytest),
      checkpoint note here.

### Part B — frontend (`/frontend`, Next.js + TypeScript + Tailwind)

- [ ] **B0 — scaffold + design system**: tokens (color, type,
      spacing, radius, motion) for dark AND light themes, glass-box
      identity (PLAN § 2.1/2.2), one accent for relevance only,
      sans for UI + monospace for scores/tokens.
- [ ] **B1 — Home**: centered search field, live index stats from
      `/index/stats`, example queries.
- [ ] **B2 — Results**: result cards (highlighted snippets, source,
      date), mode selector, filters panel, query-anatomy strip with
      removable expansions + typo undo, pagination, X-ray expansion
      showing the real explain breakdown.
- [ ] **B3 — Document page**: metadata, content with highlighted
      query terms, similar documents.
- [ ] **B4 — keyboard + a11y**: `/` focus, j/k, Enter, x (X-ray),
      Esc, Cmd/Ctrl+K palette; visible focus, AA contrast both
      themes, reduced-motion, screen-reader labels for score bars.
- [ ] **B5 — Playwright e2e**: search, filter, X-ray, document,
      typo fix, keyboard navigation. Real runs, real screenshots in
      `docs/screenshots/`.
- [ ] **B6 — dev setup**: one command for backend+frontend, CORS by
      env, sample-data load command; `make dev`.
- [ ] **Gate docs**: how-it-works + 3 questions, CHANGELOG,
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

## Exit Gate

- [ ] All endpoints return typed responses through `{detail, code}`
      errors; OpenAPI docs served; contract tests for every endpoint.
- [ ] Spelling, synonyms, autocomplete each optional, configurable,
      independently tested; corrections/expansions visible and
      removable in responses.
- [ ] Snippets: best passage, real highlight ranges, phrase handling,
      word-boundary truncation, HTML-safe; messy-document tests.
- [ ] Filters applied before ranking with true totals; cache
      invalidates on index version change (tested).
- [ ] UI: home/results/document screens, design tokens both themes,
      keyboard shortcuts, AA contrast, reduced-motion; Playwright
      suites green with real screenshots.
- [ ] One command runs backend+frontend; sample-data command works
      from a clean clone.
- [ ] All tests pass; `ruff` + `mypy --strict` clean; CI green;
      evidence recorded here.