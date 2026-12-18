"""Integration tests against a real PostgreSQL (Phase 1, ADR 005).

Skipped unless ``ATLAS_INTEGRATION_DATABASE_URL`` is set — locally that is
the Docker instance from ``docker-compose.dev.yml``; in CI it is the GitHub
Actions service container. These tests also exercise the Alembic migration
itself (``alembic upgrade head`` creates the schema the store expects).
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from atlas.ingestion.models import ContentKind, Document
from atlas.ingestion.store import SqlDocumentStore, UpsertResult

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.integration

_URL = os.environ.get("ATLAS_INTEGRATION_DATABASE_URL", "")


@pytest.fixture(scope="module")
def pg_store() -> Iterator[SqlDocumentStore]:
    if not _URL:
        pytest.skip("ATLAS_INTEGRATION_DATABASE_URL not set")
    # Every module run starts from a migrated, empty schema.
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", _URL)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    engine = sa.create_engine(_URL)
    yield SqlDocumentStore(engine)
    engine.dispose()


def make_doc(source: str) -> Document:
    return Document.new(
        canonical_source=source,
        content_kind=ContentKind.HTML,
        content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        source_system="file",
        title=f"Title for {source}",
        body="body lives on disk, never here",
        headings=["Intro", "Details"],
        author="Habib",
        published_at=datetime(2026, 3, 1, 12, 30, tzinfo=UTC),
    )


def test_migration_creates_expected_table(pg_store: SqlDocumentStore) -> None:
    engine = pg_store._engine  # test verifies migration output directly
    inspector = sa.inspect(engine)
    assert "documents" in inspector.get_table_names()
    columns = {c["name"] for c in inspector.get_columns("documents")}
    assert {"id", "canonical_source", "content_hash", "headings", "updated_at"} <= columns


def test_full_roundtrip_preserves_timezone_aware_values(pg_store: SqlDocumentStore) -> None:
    """PostgreSQL TIMESTAMP WITH TIME ZONE must survive the roundtrip exactly."""
    doc = make_doc("https://example.com/rt")
    assert pg_store.upsert(doc) is UpsertResult.CREATED
    loaded = pg_store.get(doc.id)
    assert loaded is not None
    assert loaded.published_at is not None
    assert loaded.published_at.utcoffset() is not None  # tz-aware, not naive
    assert loaded.published_at == doc.published_at
    assert loaded.created_at == doc.created_at
    assert loaded.headings == ["Intro", "Details"]
    assert loaded.author == "Habib"
    assert loaded.body == ""  # metadata store never carries the body


def test_second_import_changes_nothing_on_postgres(pg_store: SqlDocumentStore) -> None:
    doc = make_doc("https://example.com/idempotent")
    pg_store.upsert(doc)
    snapshot = _snapshot(pg_store, doc.id)
    assert pg_store.upsert(doc) is UpsertResult.UNCHANGED
    assert _snapshot(pg_store, doc.id) == snapshot


def test_unique_canonical_source_enforced(pg_store: SqlDocumentStore) -> None:
    doc = make_doc("https://example.com/dupe")
    pg_store.upsert(doc)
    impostor = doc.model_copy(update={"id": uuid.uuid4()})
    with pytest.raises(sa.exc.IntegrityError):
        pg_store.upsert(impostor)


def _snapshot(store: SqlDocumentStore, doc_id: uuid.UUID) -> tuple[object, ...]:
    from atlas.ingestion.schema import documents

    engine = store._engine
    with engine.connect() as conn:
        row = conn.execute(sa.select(documents).where(documents.c.id == doc_id)).first()
    assert row is not None
    return tuple(row)
