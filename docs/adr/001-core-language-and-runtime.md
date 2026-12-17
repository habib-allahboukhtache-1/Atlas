# ADR 001: Core Language, Runtime, and Architectural Principles

## Context
ATLAS is an independent search engine built from first principles. The core engine—including the inverted index, positional index, segment files, compression, Boolean evaluation, TF-IDF, BM25, field weighting, RRF, and evaluation metrics—must be written entirely from scratch without high-level search engine frameworks (e.g., Lucene, Elasticsearch, Whoosh, rank_bm25).

We need a primary implementation runtime that offers:
1. High clarity, readability, and explicit design for educational and portfolio transparency.
2. Strong static typing to prevent runtime errors and ensure deterministic interface boundaries.
3. Rapid iteration and testability for custom data structures and mathematical scoring.
4. Seamless integration with vector databases, embedding models, and modern API/Web frameworks.

## Decision
We select **Python 3.11+** as the core runtime for ATLAS, enforced with:
- Strict static type checking via `mypy` (`--strict`).
- High-performance linting and formatting via `ruff`.
- Modular, single-responsibility package structure under `src/atlas/`.

If specific performance profiling in Phase 10 identifies critical bottlenecks (e.g., postings list SIMD bit-packing or low-level file I/O), hot paths may be optimized via target C++/Rust extensions, but the primary reference implementation remains clean, typed Python.

## Alternatives Considered
- **Rust:** Exceptional performance and memory safety, but higher implementation friction for rapid prototyping of complex search algorithms in early phases.
- **Java / C++:** Industry standards for search engines (Lucene), but less convenient for modern hybrid search / ML / UI integration.

## Consequences
- **Positive:** Maximum code clarity, direct mapping between math and implementation, rich ecosystem for evaluation and API serving.
- **Negative:** Lower execution speed compared to C++/Rust for CPU-heavy inner loops; mitigated by optimizing index formats, data structure choices, and optional compiled extensions during Phase 10.
