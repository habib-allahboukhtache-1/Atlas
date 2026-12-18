# Changelog

All notable changes to ATLAS. Every phase ends with an entry.

## [Unreleased] — Phase 2: Text-Processing Pipeline

### Added
- `docs/adr/007`: tokenizer word policy, analyzer-bundle design, canonical
  Porter semantics, stdlib-only language detection, MinHash/LSH parameters.
- Token model (`src/atlas/analysis/tokens.py`): frozen `Token` (text,
  0-based final-stream position, character offsets) and tuple-backed
  `TokenStream`.
- Composable steps: NFKC normalization, HTML cleaning (reusing the Phase 1
  extractor), conservative boilerplate removal, Unicode tokenizer,
  lowercasing, per-language stop words (hand-rolled en/fr/de/es), sentence
  and heading segmentation, script+function-word language detection.
- From-scratch Porter stemmer (`analysis/stem.py`) behind a `Stemmer`
  protocol: 23,531/23,531 canonical-reference outputs reproduced exactly.
- Analyzer bundles (`analysis/analyzer.py`): named, immutable pipelines;
  `index_analyzer()` and `query_analyzer()` return the same object
  (tested); `reference` bundle equals the monolithic reference analyzer.
- Near-duplicate detection (`analysis/duplicates.py`): 3-token shingles,
  128 blake2b-seeded MinHash permutations, 32×4 LSH banding, exact Jaccard
  verification — deterministic, no external libraries.
- Ingestion wiring: token-stream JSON sidecars (`<doc_id>.tokens.json`)
  written on CREATED/UPDATED; language detection fills `Document.language`.
- Tests: +216 over Phase 1 (309 total: 305 unit + 4 PostgreSQL
  integration), including a 24-string snapshot gate and the reference
  corpus matched exactly.
- `docs/how-it-works/phase-2-text-analysis.md`: plain-language summary +
  3 review questions.

## [Unreleased] — Phase 1: Document Model and Ingestion v1

### Added
- `docs/adr/005`–`006`: metadata storage stack (SQLAlchemy 2.0 Core,
  Alembic, psycopg 3, PostgreSQL 16 via Docker) and parsing strategy
  (stdlib loaders + `pypdf` as the only new dependency).
- Document model (`src/atlas/ingestion/models.py`): typed `Document` with
  deterministic UUIDv5 IDs, content hash, extraction status, timestamps.
- SHA-256 content hashing and an atomic on-disk content store (raw bytes +
  cleaned text/headings keyed by document ID).
- Loaders with one explicit title policy each (ADR 006): Markdown, plain
  text, HTML (stdlib `html.parser`), SciFact JSONL, PDF (`pypdf`).
- `documents` table via SQLAlchemy 2.0 Core + Alembic revision `0001`;
  `docker-compose.dev.yml` for local PostgreSQL; Makefile `db-up`/`migrate`.
- `SqlDocumentStore` with the CREATED/UPDATED/UNCHANGED contract: UNCHANGED
  performs no write at all.
- Ingestion pipeline with per-item statuses and FAILED rows for broken
  files; `atlas ingest <path>` CLI entry point.
- Deterministic sample corpus generator (`scripts/make_sample_corpus.py`)
  and exit-gate tooling (`scripts/db_snapshot.py`).
- Tests: 93 total (89 unit incl. SQLite in-memory store + CLI, 4
  PostgreSQL integration tests marked `integration`, run in CI against a
  service container and locally against Docker).

### Verified
- Phase 1 exit gate: sample corpus (7 documents) imported twice into real
  PostgreSQL 16; second import `unchanged=7` with a byte-identical
  SHA-256 over every database row. Evidence in `docs/CURRENT_PHASE.md`.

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
