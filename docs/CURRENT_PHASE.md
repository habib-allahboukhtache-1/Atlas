# Current Phase: Phase 0 — Decisions and Foundations

## Goal
Establish repository structure, strict typing, linting, testing infrastructure, configuration schemas, baseline architectural decision records (ADRs), and a hand-computed 5-document reference corpus for validating search algorithms.

## Tasks
- [x] Create `AGENTS.md` with condensed project rules and workflow.
- [x] Create `docs/CURRENT_PHASE.md` (this file).
- [x] Create `docs/parking-lot.md` for deferred features.
- [x] Create initial ADRs in `docs/adr/`:
  - `001-core-language-and-runtime.md`
  - `002-benchmark-corpus-selection.md`
  - `003-pydantic-config-system.md`
  - `004-bm25-and-tfidf-formulation.md`
- [x] Create `docs/reference-example.md` with 5 hand-computed documents, postings, positions, TF-IDF, and BM25 math.
- [x] Set up Python environment configuration (`pyproject.toml`, `Makefile`, `.github/workflows/ci.yml`).
- [x] Create `src/atlas/` modular skeleton with strict typing configuration (`mypy --strict`, `ruff`).
- [x] Implement `src/atlas/config.py` using Pydantic Settings.
- [x] Implement unit tests validating reference calculations in `tests/test_reference_math.py` and `tests/test_config.py`.
- [x] Write `docs/how-it-works/phase-0-foundations.md`.

## Exit Gate — Verified 2026-12-18 (local run, Windows, Python 3.13.7)

- [x] **Fresh clone runs `make test` and passes** — equivalent local run:
  - `ruff check src tests` → `All checks passed!`
  - `ruff format --check src tests` → `17 files already formatted`
  - `mypy` (strict) → `Success: no issues found in 17 source files`
  - `pytest --cov=atlas` → **20 passed, 100% coverage** (config + reference math)
- [x] **Reference example committed** — `docs/reference-example.md`, values
  independently re-verified with Python (`math.log`) and pinned by tests at ±1e-6.
  Note: first draft contained a corpus inconsistency (`dog` listed in D3's
  postings though D3 has no `dog`); caught by the tests, fixed in the doc,
  never in the test.
- [x] **ADR 001–004 committed** under `docs/adr/`.
- [x] **CI workflow** — `.github/workflows/ci.yml` runs ruff, format check,
  mypy and pytest on every push to main. (First green run visible on GitHub
  Actions after the initial push.)
