# Changelog

All notable changes to ATLAS. Every phase ends with an entry.

## [Unreleased] — Phase 0: Decisions and Foundations

### Added
- `AGENTS.md`: condensed non-negotiable rules and per-phase workflow.
- `docs/CURRENT_PHASE.md`: Phase 0 tracking with exit-gate evidence.
- `docs/parking-lot.md`: deferred ideas from later phases.
- `docs/adr/001`–`004`: core runtime, benchmark corpus, config system,
  exact TF-IDF/BM25 formulas.
- `docs/reference-example.md`: 5-document toy corpus with fully hand-computed
  token streams, positional postings, TF-IDF and BM25 arithmetic.
- `docs/how-it-works/phase-0-foundations.md`: plain-language summary + 3
  review questions.
- Package skeleton `src/atlas/` (13 single-responsibility modules, typed).
- `src/atlas/config.py`: Pydantic settings (BM25, ranking weights, storage,
  evaluation) with `ATLAS_`-prefixed env overrides.
- Tooling: `pyproject.toml` (ruff, mypy strict, pytest), `Makefile`,
  `.github/workflows/ci.yml`.
- Test suite: 20 tests, 100% coverage; reference math pinned at ±1e-6.

### Fixed
- Reference corpus inconsistency: `dog` postings claimed D3 though D3 has no
  `dog` (df corrected to 1; Q2 now matches D2 only under AND semantics).
  Caught by tests; fixed in the document, never in the test.
- `isolated_settings()` now truly ignores environment variables.
