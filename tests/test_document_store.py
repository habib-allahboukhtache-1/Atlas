"""Unit tests for the metadata store (Phase 1).

Run against in-memory SQLite: fast, no Docker needed. The same code path
runs against PostgreSQL in the integration tests (marked ``integration``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa

from atlas.ingestion.models import ContentKind, Document, ExtractionStatus
from atlas.ingestion.schema import metadata
from atlas.ingestion.store import SqlDocumentStore, UpsertResult

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def store() -> Iterator[SqlDocumentStore]:
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    yield SqlDocumentStore(engine)
    engine.dispose()


def make_doc(source: str = "data/a.md", **overrides: object) -> Document:
    kwargs: dict[str, object] = {
        "canonical_source": source,
        "content_kind": ContentKind.MARKDOWN,
        "content_hash": "ab" * 32,
        "source_system": "file",
        "title": "Doc A",
        "body": "ignored by the store",
        "headings": ["Doc A", "Intro"],
    }
    kwargs.update(overrides)
    return Document.new(**kwargs)  # type: ignore[arg-type]


def test_upsert_creates_then_reads_back(store: SqlDocumentStore) -> None:
    doc = make_doc()
    assert store.upsert(doc) is UpsertResult.CREATED
    assert store.count() == 1

    loaded = store.get(doc.id)
    assert loaded is not None
    assert loaded.id == doc.id
    assert loaded.canonical_source == doc.canonical_source
    assert loaded.title == "Doc A"
    assert loaded.headings == ["Doc A", "Intro"]
    assert loaded.content_kind is ContentKind.MARKDOWN
    assert loaded.extraction_status is ExtractionStatus.PENDING
    assert loaded.body == ""  # body is not persisted in metadata


def test_upsert_unchanged_when_identical(store: SqlDocumentStore) -> None:
    """The idempotency contract: second import of the same doc changes nothing."""
    doc = make_doc()
    store.upsert(doc)
    first_row = _raw_row(store, doc.id)
    assert store.upsert(doc) is UpsertResult.UNCHANGED
    assert _raw_row(store, doc.id) == first_row  # not even updated_at moved


def test_upsert_updated_when_hash_changes(store: SqlDocumentStore) -> None:
    doc = make_doc()
    store.upsert(doc)
    changed = doc.model_copy(
        update={"content_hash": "cd" * 32, "updated_at": datetime(2030, 1, 1, tzinfo=UTC)}
    )
    assert store.upsert(changed) is UpsertResult.UPDATED
    loaded = store.get(doc.id)
    assert loaded is not None
    assert loaded.content_hash == "cd" * 32


def test_upsert_updated_when_title_changes(store: SqlDocumentStore) -> None:
    doc = make_doc()
    store.upsert(doc)
    renamed = doc.model_copy(update={"title": "New Title"})
    assert store.upsert(renamed) is UpsertResult.UPDATED
    loaded = store.get(doc.id)
    assert loaded is not None
    assert loaded.title == "New Title"


def test_get_by_source(store: SqlDocumentStore) -> None:
    doc = make_doc("https://example.com/x")
    store.upsert(doc)
    assert store.get_by_source("https://example.com/x") is not None
    assert store.get_by_source("missing") is None


def test_get_missing_returns_none(store: SqlDocumentStore) -> None:
    assert store.get(uuid.uuid4()) is None


def test_duplicate_canonical_source_rejected(store: SqlDocumentStore) -> None:
    """Two different IDs with the same source violate the unique constraint."""
    doc_a = make_doc("same-source")
    doc_b = make_doc("same-source")
    doc_b = doc_b.model_copy(update={"id": uuid.uuid4()})
    store.upsert(doc_a)
    with pytest.raises(sa.exc.IntegrityError):
        store.upsert(doc_b)


def test_count(store: SqlDocumentStore) -> None:
    assert store.count() == 0
    store.upsert(make_doc("a"))
    store.upsert(make_doc("b"))
    assert store.count() == 2


def _raw_row(store: SqlDocumentStore, doc_id: uuid.UUID) -> tuple[object, ...]:
    """Snapshot the full stored row (dialect-neutral) to prove nothing moved."""
    from atlas.ingestion.schema import documents

    engine = store._engine  # test inspects raw storage state on purpose
    with engine.connect() as conn:
        row = conn.execute(sa.select(documents).where(documents.c.id == doc_id)).first()
    assert row is not None
    return tuple(row)


# -- ping: cold-start retry behavior (Phase 11 addendum) --------------------


def test_ping_ok_on_a_live_database(store: SqlDocumentStore) -> None:
    assert store.ping() == (True, None)


def test_ping_retries_through_a_cold_start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A scale-to-zero database fails the first connects; ping recovers."""
    engine = sa.create_engine(f"sqlite:///{(tmp_path / 'wake.db').as_posix()}")
    real_connect = sa.Engine.connect
    attempts = {"count": 0}

    def cold_connect(engine_self: sa.Engine, *args: object, **kwargs: object) -> sa.Connection:
        attempts["count"] += 1
        if attempts["count"] < 3:
            # What a waking Neon looks like to SQLAlchemy: refused, then fine.
            raise sa.exc.OperationalError("SELECT 1", {}, Exception("the database is waking"))
        return real_connect(engine_self)

    monkeypatch.setattr(sa.Engine, "connect", cold_connect)
    woke = SqlDocumentStore(engine)
    ok, error = woke.ping(attempts=5, backoff_seconds=0.01)
    assert ok is True
    assert error is None
    assert attempts["count"] == 3
    engine.dispose()


def test_ping_reports_the_last_error_after_all_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def dead_connect(engine_self: sa.Engine, *args: object, **kwargs: object) -> sa.Connection:
        raise sa.exc.OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(sa.Engine, "connect", dead_connect)
    engine = sa.create_engine("sqlite://")
    store = SqlDocumentStore(engine)
    ok, error = store.ping(attempts=3, backoff_seconds=0.001)
    assert ok is False
    assert error is not None
    assert "OperationalError" in error
    engine.dispose()
