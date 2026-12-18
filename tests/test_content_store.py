"""Tests for hashing and the on-disk content store (Phase 1)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest

from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.hashing import content_hash

if TYPE_CHECKING:
    from pathlib import Path


def test_content_hash_known_vector() -> None:
    """SHA-256 of 'abc' is a well-known constant (independent verification)."""
    assert content_hash(b"abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_content_hash_deterministic_and_distinguishing() -> None:
    assert content_hash(b"x") == content_hash(b"x")
    assert content_hash(b"x") != content_hash(b"y")


@pytest.fixture
def store(tmp_path: Path) -> ContentStore:
    return ContentStore(tmp_path / "content")


def test_save_and_load_raw_roundtrip(store: ContentStore) -> None:
    doc_id = uuid.uuid4()
    raw = b"\x00\x01binary content"
    path = store.save_raw(doc_id, raw)
    digest = content_hash(raw)
    assert path.name == f"{digest}.bin"
    assert store.load_raw(doc_id, digest) == raw


def test_save_raw_same_content_is_noop(store: ContentStore) -> None:
    doc_id = uuid.uuid4()
    first = store.save_raw(doc_id, b"same")
    second = store.save_raw(doc_id, b"same")
    assert first == second
    assert len(store.list_raw(doc_id)) == 1


def test_save_raw_different_content_accumulates(store: ContentStore) -> None:
    doc_id = uuid.uuid4()
    store.save_raw(doc_id, b"v1")
    store.save_raw(doc_id, b"v2")
    assert len(store.list_raw(doc_id)) == 2


def test_save_and_load_cleaned_roundtrip(store: ContentStore) -> None:
    doc_id = uuid.uuid4()
    store.save_cleaned(doc_id, "body text", ["Head One", "Head Two"])
    assert store.has_cleaned(doc_id)
    body, headings = store.load_cleaned(doc_id)
    assert body == "body text"
    assert headings == ["Head One", "Head Two"]


def test_cleaned_unicode_preserved(store: ContentStore) -> None:
    doc_id = uuid.uuid4()
    store.save_cleaned(doc_id, "café — 猫", ["tïtlé"])
    body, headings = store.load_cleaned(doc_id)
    assert body == "café — 猫"
    assert headings == ["tïtlé"]


def test_load_cleaned_missing_raises(store: ContentStore) -> None:
    with pytest.raises(FileNotFoundError):
        store.load_cleaned(uuid.uuid4())


def test_list_raw_missing_dir_empty(store: ContentStore) -> None:
    assert store.list_raw(uuid.uuid4()) == []
