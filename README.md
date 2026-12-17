# ATLAS

An independent, from-scratch search engine built to understand every layer of modern search: ingestion, text processing, inverted index, Boolean retrieval, TF-IDF, BM25, hybrid/semantic search, evaluation, and a "glass box" UI that shows its work.

**Status:** Phase 0 — Decisions and Foundations.

## Why from scratch?

Every core component — inverted index, positional postings, segment files, compression, Boolean evaluation, TF-IDF, BM25, field-weighted ranking, RRF, and all evaluation metrics — is implemented by us. No Elasticsearch, no Lucene, no Whoosh, no rank_bm25.

## Repository layout

```
docs/            Plan, ADRs, phase tracking, reference example
src/atlas/       Engine source (one module per responsibility)
tests/           Pytest suite (algorithms verified against docs/reference-example.md)
.github/         CI workflows
```

## Development

```sh
make install    # create venv + install dependencies
make lint       # ruff + mypy --strict
make test       # pytest
```

See `AGENTS.md` for engineering rules and `docs/PLAN.md` for the phased plan.
