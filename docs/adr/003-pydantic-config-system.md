# ADR 003: Centralized Strongly Typed Configuration System

## Context
Search engine ranking algorithms, inverted index settings, file paths, vector DB connections, and API endpoints involve dozens of tunable parameters (e.g., BM25 parameters $k_1$ and $b$, field weights for title/body, segment flushing thresholds). Hardcoding these values or scattering them across modules leads to configuration drift and non-reproducible evaluation results.

## Decision
We implement a single centralized, strongly typed configuration system using **Pydantic Settings** (`pydantic-settings`).

Key characteristics:
- Root settings object: `AtlasSettings` in `src/atlas/config.py`.
- Sub-configs grouped by domain: `BM25Config`, `RankingWeights`, `StorageConfig`, `VectorConfig`.
- Environment variable overrides with standard prefix `ATLAS_` (e.g. `ATLAS_BM25__K1=1.2`).
- Serialization capabilities to dump exact run configurations into evaluation report output files.

## Alternatives Considered
- **Plain Python Dictionaries:** Lack validation, type safety, and IDE auto-completion.
- **YAML / TOML Files Only:** Harder to override in CI/CD pipelines or environment variables dynamically.

## Consequences
- **Positive:** Type-safe settings validation at startup, clear parameter provenance in evaluation runs, simple environment variable overrides.
- **Negative:** Minor third-party dependency (`pydantic` & `pydantic-settings`), fully justified by schema validation safety.
