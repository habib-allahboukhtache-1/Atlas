# Atlas Ingestion Guide

Atlas ingests documents in small, testable steps. Every raw file is kept
exactly as it arrived, and a SHA-256 hash of the raw bytes decides whether
an import changed anything.

## Idempotency

Importing the same corpus twice must change nothing the second time. The
pipeline compares content hashes and skips identical documents entirely.

## Content Types

Markdown, plain text, HTML, SciFact JSONL and PDF all load into one
document model. Loaders differ only in how they find the title and the
main text.
