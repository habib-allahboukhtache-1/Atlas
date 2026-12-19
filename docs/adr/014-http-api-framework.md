# ADR 014: HTTP API framework, versioning and error format

- Status: accepted (2026-12-19, Phase 6)

## Context

Phase 6 needs a REST API over the Phase 4 `search()` surface with
OpenAPI docs, typed models and a UI consumer. AGENTS.md rule 1
permits external libraries "for HTTP" only - search logic stays
ours, the transport does not.

## Decision

- **FastAPI + uvicorn** (new base dependencies). Justification:
  Pydantic is already a core dependency (ADR 003), FastAPI is built
  on it, and it serves OpenAPI docs (`/docs`) from the type hints -
  the plan explicitly requires OpenAPI docs. Alternative: stdlib
  `http.server` - rejected: no OpenAPI, no typed validation, more
  boilerplate for less honesty. Flask/Starlette-direct: no type-driven
  contract for free.
- **Versioned routes**: everything under `/api/v1/`. Breaking changes
  get `/api/v2/`, never a silent v1 change.
- **Error format**: every non-2xx body is `{"detail": str, "code":
  str}` with a stable machine-readable `code` (`invalid_query`,
  `not_found`, `validation_error`, `internal_error`, ...). One global
  exception-handler mapping; endpoints never invent ad-hoc error
  shapes.
- **Limits** (config, defaults in `ApiSettings`): max query length
  512 chars, max page_size 50, max page such that page*page_size <=
  1000. Violations are `validation_error` 422s, not silent truncation.
- **CORS** by environment (`ATLAS_API__CORS_ORIGINS`), default
  `["http://localhost:3000"]` - the dev frontend only. No `*` default.
- **App factory** `create_app()` with dependency injection: the store,
  index and settings are constructed by the factory (or injected in
  tests), so tests run against a throwaway SQLite + temp index without
  env mutation.
- **Latency numbers in responses** are measured per request; the UI
  may display them, never estimates.

## Consequences

- `fastapi` and `uvicorn` join the base install (runtime transport).
- The API layer imports `search()` but never wraps or replaces it;
  ranking stays byte-identical to Phase 4/5 behavior (pinned by
  contract tests comparing API results to direct `search()` calls).