# Current Phase: Phase 1 — Document Model and Ingestion v1

Previous phase: Phase 0 (complete, tagged `phase-0`). See CHANGELOG.md.

## Goal
Get documents into the system in a clean, repeatable way: one typed document
model, idempotent ingestion, PostgreSQL metadata (migrations from day one),
raw + cleaned content on disk, and loaders for the benchmark dataset,
Markdown/plain text, HTML and PDF.

## Tasks
- [x] ADR 005: storage stack (SQLAlchemy 2.0 + Alembic + psycopg v3, PostgreSQL via Docker for dev).
- [x] ADR 006: parsing strategy and dependencies (stdlib HTML parser, pypdf for PDF).
- [x] Document model: stable ID, canonical source, title, description, main text, headings, language, dates, author, source, content type, content hash, extraction status, timestamps.
- [x] Content hashing (SHA-256 of raw bytes) for idempotency and exact dedup.
- [x] On-disk content store: raw bytes + cleaned content keyed by document ID.
- [x] Loaders, all emitting the same document model, with one explicit title policy per loader:
  - Markdown / plain text
  - HTML (stdlib html.parser — no new dependency)
  - Benchmark JSONL (SciFact format)
  - PDF (via pypdf — new dependency, justified in ADR 006)
- [x] Metadata store: PostgreSQL via SQLAlchemy 2.0 Core + Alembic migration (day one).
- [x] Ingestion pipeline: load → hash → dedup → persist, with result statuses
      (created / updated / unchanged; failed files are persisted as FAILED rows).
- [x] Idempotency: importing the corpus twice changes nothing the second time.

## Out of scope (parking lot)
- Near-duplicate detection (MinHash/SimHash) → Phase 2.
- Language detection → Phase 2.
- Web crawling → Phase 8.

## Exit Gate — VERIFIED 2026-12-18

### 1. Import the full sample corpus twice; the second import changes nothing
(real PostgreSQL 16 in Docker, `docker-compose.dev.yml`, migration `0001`
applied via `alembic upgrade head`; corpus = `examples/corpus/`, 5 files →
7 documents, generated deterministically by `scripts/make_sample_corpus.py`)

First import:

```
  created  examples\corpus\abstract.pdf
  created  examples\corpus\atlas.md
  created  scifact://sample-1
  created  scifact://sample-2
  created  scifact://sample-3
  created  examples\corpus\notes.txt
  created  examples\corpus\ranking.html
total: 7 document(s) — created=7, updated=0, unchanged=0, failed=0
rows=7 table_hash=dab9a191043fba8f06f2d0689286dd1254fa2039f8b48bb77ce8f03a3cc06089
```

Second import (immediately after):

```
unchanged  examples\corpus\abstract.pdf
unchanged  examples\corpus\atlas.md
unchanged  scifact://sample-1
unchanged  scifact://sample-2
unchanged  scifact://sample-3
unchanged  examples\corpus\notes.txt
unchanged  examples\corpus\ranking.html
total: 7 document(s) — created=0, updated=0, unchanged=7, failed=0
rows=7 table_hash=dab9a191043fba8f06f2d0689286dd1254fa2039f8b48bb77ce8f03a3cc06089
```

`table_hash` (SHA-256 over every row of `documents`, `scripts/db_snapshot.py`)
is byte-identical: the second import wrote nothing — not even `updated_at`.
The UNCHANGED contract is additionally pinned by unit tests that compare raw
database rows before/after (`tests/test_document_store.py`,
`tests/test_pipeline.py`).

### 2. All unit tests pass; `ruff` and `mypy --strict` clean

```
ruff check src tests scripts   -> All checks passed!
ruff format --check            -> 42 files already formatted
mypy (strict)                  -> Success: no issues found in 40 source files
pytest (unit + integration)    -> 93 passed in 1.84s   (0 skipped; the 4
                                  PostgreSQL integration tests ran against
                                  the live Docker instance)
```

### 3. CI green on the final push

- Final push `6719a98` ("fix: add .gitattributes..."), run 50195691846:
  **success** in 45s.
- CI log confirms `93 passed in 1.02s` — the 4 PostgreSQL integration tests
  ran against the GitHub Actions `postgres:16-alpine` service container
  (nothing skipped).