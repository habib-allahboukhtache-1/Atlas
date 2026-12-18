# ADR 005: Metadata Storage Stack — PostgreSQL + SQLAlchemy 2.0 Core + Alembic

## Context
Phase 1 requires durable document metadata with migrations from day one
(PLAN.md). The engine core stays from-scratch; storage plumbing is
infrastructure and is explicitly allowed as a library. We need:

- A typed Python API to read/write metadata.
- Real migrations (not `create_all`) so schema evolution is tracked.
- PostgreSQL as the production target (per plan), runnable locally via Docker.
- A test story that does not require a database for pure-logic unit tests.

## Decision
- **PostgreSQL 16** running in Docker for local development
  (`docker-compose.dev.yml`, database `atlas`, user `atlas`).
- **SQLAlchemy 2.0 (Core, typed)** for metadata access — tables as typed
  `Table` objects, no ORM layer, keeping queries explicit and deterministic.
- **Alembic** for migrations, initialized in Phase 1 with the first
  `documents` table revision. Migrations run via `make migrate` /
  `alembic upgrade head`.
- **psycopg 3** (`psycopg[binary]`) as the driver.
- The metadata store is exposed behind a typed `DocumentStore` protocol so
  the ingestion pipeline is testable without PostgreSQL; DB-backed tests are
  marked `integration` and run against the Docker instance / CI service.

### New dependencies and why (AGENTS.md rule 6)
| Dependency | Why |
| --- | --- |
| `sqlalchemy>=2.0` | Typed schema definitions + migrations support; storage plumbing, not search logic. |
| `alembic>=1.13` | Versioned schema migrations from day one (plan requirement). |
| `psycopg[binary]>=3.1` | PostgreSQL 3 driver. |

## Alternatives Considered
- **Raw psycopg + hand-rolled SQL migrations:** fewer dependencies and more
  "from scratch" purity, but reinvents migration tooling with real risk of
  subtle bugs; low educational value relative to cost.
- **SQLite:** simpler locally, but diverges from the mandated production
  target (JSONB, types, concurrency) and would make the migration story a lie.
- **Full ORM (SQLAlchemy ORM sessions):** more magic, less explicit; Core
  keeps every query visible — fits our "show its work" principle.

## Consequences
- **Positive:** production-faithful storage, real migrations, typed access,
  unit tests never need a DB.
- **Negative:** local dev requires Docker (documented, one command);
  three new dependencies, each infrastructure-only.
