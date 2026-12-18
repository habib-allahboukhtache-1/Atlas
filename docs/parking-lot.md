# ATLAS Parking Lot

This document tracks ideas, enhancements, and stretch goals deferred from earlier phases to maintain focus on the current phase objectives.

## Phase 1: Ingestion
- MinHash / SimHash near-duplicate detection for web ingestion.
- Custom extractors for specialized file types (e.g., EPUB, DOCX).
- CSS-aware HTML boilerplate removal (Phase 2 candidate; v1 stdlib extraction is basic).
- PDF title extraction via first-page heading heuristics (ADR 006 defers to v2).
- `pdfplumber`/`pdfminer.six` evaluation if `pypdf` extraction quality is insufficient.

## Phase 3: Index Core
- Dynamic pruning via WAND / Block-Max WAND algorithm for top-K retrieval acceleration.
- Specialized compression schemes (e.g., Elias-Fano, PForDelta) beyond Variable Byte / Delta encoding.

## Phase 6: Search & API
- Phonetic matching (Soundex / Metaphone) for name queries.

## Phase 7: Semantic & Hybrid
- Cross-encoder reranking optimization using ONNX Runtime for CPU acceleration.
- Dense-sparse hybrid search with SPLADE.

## Phase 12: Expansion (Post v1.0)
- Learning-to-Rank (LTR) model using XGBoost / LightGBM.
- Multilingual and Arabic/Darija custom stemmer and morphological analyzer.
- Distributed sharded index cluster over gRPC.
