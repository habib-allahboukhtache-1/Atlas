# Phase 1, in plain language: how a document gets into ATLAS

Phase 0 gave us rules, a reference corpus with hand-computed math, and typed
config. Phase 1 turns raw files into documents the rest of the system can
trust.

## The journey of one file

1. **Read the bytes.** The pipeline (`src/atlas/ingestion/pipeline.py`) reads
   the file as raw bytes and asks the loaders which one claims it
   (`can_load`). Markdown, plain text, HTML, SciFact JSONL and PDF are all
   supported; each loader has one explicit title policy (ADR 006).
2. **Save the raw bytes first.** Before anything can fail halfway, the exact
   original bytes are written to the content store
   (`data/content/raw/<doc_id>/<sha256>.bin`). The raw original is sacred:
   a crash or a broken PDF still loses nothing.
3. **Hash.** SHA-256 of the raw bytes becomes the document's `content_hash`.
   This single digest drives every "did anything change?" decision.
4. **Deterministic ID.** The document ID is UUIDv5 of the canonical source
   (file path, or `scifact://<id>`), so re-importing the same source always
   produces the same ID.
5. **Upsert.** The metadata store (PostgreSQL, SQLAlchemy 2.0 Core) compares
   the incoming document against the stored row. Three outcomes:
   `CREATED`, `UPDATED`, or `UNCHANGED`. UNCHANGED performs *no write at
   all* — not even the `updated_at` timestamp. That is the whole idempotency
   guarantee in one sentence.
6. **Cleaned content.** Only when something changed do we write the cleaned
   text and headings to disk (`data/content/cleaned/<doc_id>.txt/.json`).

The split matters: PostgreSQL holds small, queryable metadata; the big text
lives on disk keyed by document ID. The database never carries bodies.

## Why it can't drift

- **Migrations from day one:** the `documents` table is created by Alembic
  revision `0001`, never by hand. CI and integration tests run the real
  migration against a real PostgreSQL service container.
- **One config, one URL:** the CLI, the library and Alembic all read the
  same typed settings (`atlas.config`), so they can't disagree about the
  database.
- **Failures are data:** a broken PDF is stored with `extraction_status =
  failed` and its raw bytes preserved, so an operator can see and retry it.

## The evidence (no invented numbers)

Importing `examples/corpus/` (5 files, 7 documents) twice against Docker
PostgreSQL 16: first run `created=7`, second run `unchanged=7`, and a
SHA-256 over every database row was byte-identical before and after the
second import. Full evidence in `docs/CURRENT_PHASE.md`.

## Three questions to check your understanding

1. Why does an UNCHANGED upsert skip the write entirely instead of just
   refreshing `updated_at`? What would break if it refreshed the timestamp?
2. The raw bytes are saved *before* the metadata row is written. What
   failure scenario does that ordering protect against, and what would the
   system look like if the order were reversed?
3. Two different files (`a.md` and a copy `b.md`) produce two documents with
   different IDs but, after copying, potentially identical content. Which
   field(s) tell them apart, and what will Phase 2 add on top of that?