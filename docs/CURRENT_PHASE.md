# Current Phase: Phase 1 — Document Model and Ingestion v1

Previous phase: Phase 0 (complete, tagged `phase-0`). See CHANGELOG.md.

## Goal
Get documents into the system in a clean, repeatable way: one typed document
model, idempotent ingestion, PostgreSQL metadata (migrations from day one),
raw + cleaned content on disk, and loaders for the benchmark dataset,
Markdown/plain text, HTML and PDF.

## Tasks
- [ ] ADR 005: storage stack (SQLAlchemy 2.0 + Alembic + psycopg v3, PostgreSQL via Docker for dev).
- [ ] ADR 006: parsing strategy and dependencies (stdlib HTML parser, pypdf for PDF).
- [ ] Document model: stable ID, canonical source, title, description, main text, headings, language, dates, author, source, content type, content hash, extraction status, timestamps.
- [ ] Content hashing (SHA-256 of raw bytes) for idempotency and exact dedup.
- [ ] On-disk content store: raw bytes + cleaned content keyed by document ID.
- [ ] Loaders, all emitting the same document model, with one explicit title policy per loader:
  - Markdown / plain text
  - HTML (stdlib html.parser — no new dependency)
  - Benchmark JSONL (SciFact format)
  - PDF (via pypdf — new dependency, justified in ADR 006)
- [ ] Metadata store: PostgreSQL via SQLAlchemy 2.0 Core + Alembic migration (day one).
- [ ] Ingestion pipeline: load → hash → dedup → persist, with result statuses
      (created / updated / unchanged / duplicate).
- [ ] Idempotency: importing the corpus twice changes nothing the second time.

## Out of scope (parking lot)
- Near-duplicate detection (MinHash/SimHash) → Phase 2.
- Language detection → Phase 2.
- Web crawling → Phase 8.

## Exit Gate
- [ ] Import the full sample corpus twice; the second import changes nothing
      (verified against a real PostgreSQL instance; evidence recorded here).
- [ ] All unit tests pass; `ruff` and `mypy --strict` clean.
- [ ] CI green on the final push.
