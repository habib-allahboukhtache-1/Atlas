# Current Phase: Phase 0 — Decisions and Foundations

## Goal
Establish repository structure, strict typing, linting, testing infrastructure, configuration schemas, baseline architectural decision records (ADRs), and a hand-computed 5-document reference corpus for validating search algorithms.

## Tasks
- [x] Create `AGENTS.md` with condensed project rules and workflow.
- [x] Create `docs/CURRENT_PHASE.md` (this file).
- [ ] Create `docs/parking-lot.md` for deferred features.
- [ ] Create initial ADRs in `docs/adr/`:
  - `001-core-language-and-runtime.md`
  - `002-benchmark-corpus-selection.md`
  - `003-pydantic-config-system.md`
  - `004-bm25-and-tfidf-formulation.md`
- [ ] Create `docs/reference-example.md` with 5 hand-computed documents, postings, positions, TF-IDF, and BM25 math.
- [ ] Set up Python environment configuration (`pyproject.toml`, `Makefile`, `.github/workflows/ci.yml`).
- [ ] Create `src/atlas/` modular skeleton with strict typing configuration (`mypy --strict`, `ruff`).
- [ ] Implement `src/atlas/config.py` using Pydantic Settings.
- [ ] Implement unit tests validating reference calculations in `tests/test_reference_math.py` and `tests/test_config.py`.

## Exit Gate Checklist
- [ ] Fresh clone passes `make test` and `make lint`.
- [ ] `docs/reference-example.md` is committed with complete manual arithmetic.
- [ ] ADR 001 through ADR 004 are committed.
- [ ] CI workflow runs lint, mypy, and pytest on push.
