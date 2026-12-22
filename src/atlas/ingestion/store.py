"""Document metadata store (Phase 1, ADR 005).

A typed :class:`DocumentStore` protocol plus a SQLAlchemy Core
implementation. Metadata only: ``body`` lives in the content store on disk
and comes back empty from the store — the pipeline loads it separately.

Upsert semantics (the idempotency contract):

- no row for the ID → INSERT → ``CREATED``
- row exists and every persisted field differs → UPDATE (bumps
  ``updated_at``) → ``UPDATED``
- row exists and every persisted field matches → no write at all (not even
  ``updated_at``) → ``UNCHANGED``

The ``UNCHANGED`` path is what makes "import twice, second import changes
nothing" true.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

import sqlalchemy as sa

from atlas.ingestion.models import ContentKind, Document, ExtractionStatus
from atlas.ingestion.schema import documents

if TYPE_CHECKING:
    import uuid


class UpsertResult(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


# Fields compared for change detection. Timestamps and body are excluded:
# timestamps are store-managed, body is not persisted here.
_COMPARE_FIELDS: tuple[str, ...] = (
    "canonical_source",
    "title",
    "description",
    "language",
    "published_at",
    "author",
    "source_system",
    "content_kind",
    "content_hash",
    "extraction_status",
    "headings",
)


class DocumentStore(Protocol):
    """Persistence boundary for document metadata."""

    def get(self, doc_id: uuid.UUID) -> Document | None: ...

    def get_by_source(self, canonical_source: str) -> Document | None: ...

    def upsert(self, doc: Document) -> UpsertResult: ...

    def count(self) -> int: ...

    def all_documents(self) -> list[Document]:
        """Every stored document, ordered by id (deterministic iteration)."""
        ...


def _norm(name: str, value: object) -> object:
    """Normalize a field value for cross-dialect change detection.

    Enums compare by string value; datetimes compare as UTC timestamps so
    an aware value (PostgreSQL) matches the naive value SQLite returns.
    """
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).timestamp()
    if isinstance(value, ContentKind | ExtractionStatus):
        return value.value
    return value


def _row_to_document(row: sa.RowMapping) -> Document:
    return Document(
        id=row["id"],
        canonical_source=row["canonical_source"],
        title=row["title"],
        description=row["description"],
        body="",  # content lives in the content store, not here
        headings=list(row["headings"]),
        language=row["language"],
        published_at=row["published_at"],
        author=row["author"],
        source_system=row["source_system"],
        content_kind=ContentKind(row["content_kind"]),
        content_hash=row["content_hash"],
        extraction_status=ExtractionStatus(row["extraction_status"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _doc_values(doc: Document) -> dict[str, object]:
    return {
        "id": doc.id,
        "canonical_source": doc.canonical_source,
        "title": doc.title,
        "description": doc.description,
        "language": doc.language,
        "published_at": doc.published_at,
        "author": doc.author,
        "source_system": doc.source_system,
        "content_kind": doc.content_kind.value,
        "content_hash": doc.content_hash,
        "extraction_status": doc.extraction_status.value,
        "headings": doc.headings,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
    }


class SqlDocumentStore:
    """SQLAlchemy Core implementation of :class:`DocumentStore`.

    Works on PostgreSQL (production) and SQLite (unit tests). Not
    transaction-safe across processes by itself; the pipeline wraps a whole
    import in one transaction where needed.
    """

    def __init__(self, engine: sa.Engine) -> None:
        self._engine = engine

    def get(self, doc_id: uuid.UUID) -> Document | None:
        with self._engine.connect() as conn:
            stmt = sa.select(documents).where(documents.c.id == doc_id)
            row = conn.execute(stmt).mappings().first()
        return _row_to_document(row) if row is not None else None

    def get_by_source(self, canonical_source: str) -> Document | None:
        with self._engine.connect() as conn:
            stmt = sa.select(documents).where(documents.c.canonical_source == canonical_source)
            row = conn.execute(stmt).mappings().first()
        return _row_to_document(row) if row is not None else None

    def upsert(self, doc: Document) -> UpsertResult:
        values = _doc_values(doc)
        with self._engine.begin() as conn:
            stmt = sa.select(documents).where(documents.c.id == doc.id)
            row = conn.execute(stmt).mappings().first()
            if row is None:
                conn.execute(sa.insert(documents).values(**values))
                return UpsertResult.CREATED
            existing_values = _doc_values(_row_to_document(row))
            changed = any(
                _norm(name, existing_values[name]) != _norm(name, values[name])
                for name in _COMPARE_FIELDS
            )
            if not changed:
                return UpsertResult.UNCHANGED
            new_values = {name: values[name] for name in _COMPARE_FIELDS}
            new_values["updated_at"] = doc.updated_at
            update_stmt = sa.update(documents).where(documents.c.id == doc.id).values(**new_values)
            conn.execute(update_stmt)
            return UpsertResult.UPDATED

    def count(self) -> int:
        with self._engine.connect() as conn:
            result = conn.execute(sa.select(sa.func.count()).select_from(documents))
            value = result.scalar_one()
            assert value is not None
            return int(value)

    def ping(self, *, attempts: int = 1, backoff_seconds: float = 0.5) -> tuple[bool, str | None]:
        """Check the database is reachable, retrying for cold starts.

        Free managed Postgres (Neon) scales to zero: the first connection
        of a wake-up may fail or stall, so readiness retries with
        backoff. Returns (ok, last_error).
        """
        import time

        last_error: str | None = None
        for attempt in range(1, attempts + 1):
            try:
                with self._engine.connect() as conn:
                    conn.execute(sa.select(1))
                return True, None
            except sa.exc.SQLAlchemyError as error:
                last_error = f"{type(error).__name__}: {error}"
                if attempt < attempts:
                    time.sleep(backoff_seconds * attempt)
        return False, last_error

    def all_documents(self) -> list[Document]:
        with self._engine.connect() as conn:
            stmt = sa.select(documents).order_by(documents.c.id)
            rows = conn.execute(stmt).mappings().all()
        return [_row_to_document(row) for row in rows]
