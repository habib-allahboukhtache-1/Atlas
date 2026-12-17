# ATLAS Agent Guidelines & Core Rules

## Non-Negotiable Core Rules
1. **From-Scratch IR Core:** The inverted index, positional index, segment files, compression (VByte / Delta), Boolean evaluation, TF-IDF, BM25, field-weighted ranking, RRF, and all evaluation metrics (NDCG, MAP, MRR, Precision, Recall) MUST be implemented by us. Do NOT use Lucene, Elasticsearch, OpenSearch, Whoosh, rank_bm25, or external search engine abstractions. External libraries are permitted only for HTTP, parsing, PDF extraction, embeddings, vector storage (Qdrant), queues, and UI.
2. **Tests First for Algorithms:** Every ranking or index algorithm must be validated against hand-computed reference values (`docs/reference-example.md`).
3. **No Invented Numbers:** Every benchmark, latency metric, and evaluation score must originate from real executable runs.
4. **No Weakening Tests:** Never alter test assertions to force a pass. Fix underlying defects.
5. **Deterministic, Typed, Modular Architecture:** Strict Python 3.11+ type hints (`mypy --strict`). Single responsibility per module.
6. **Explicit Dependencies:** Justify any new third-party dependency before adding it.
7. **Strict Phase Isolation:** Implement only tasks defined in `docs/CURRENT_PHASE.md`. Future ideas must be documented in `docs/parking-lot.md`.
8. **Architectural Decision Records (ADR):** Record all structural, mathematical, and architectural decisions under `docs/adr/`.

## Phased Workflow
For every phase:
1. Update `docs/CURRENT_PHASE.md` with goals, tasks, and exit gates.
2. Produce implementation plan for approval.
3. Build in small, atomic, testable chunks. Run linters (`ruff`) and tests (`pytest`) after each chunk.
4. Execute and report phase exit gate verification evidence.
5. Write a plain-language "how it works" summary in `docs/` with 3 verification questions.
6. Commit and push progress in small, clear commits.
