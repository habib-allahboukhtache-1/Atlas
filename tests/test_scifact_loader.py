"""Tests for the SciFact JSONL loader (Phase 1)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from atlas.ingestion.loaders.base import ExtractionError, RawItem
from atlas.ingestion.loaders.scifact_loader import SciFactLoader
from atlas.ingestion.models import ContentKind


def line(doc_id: str, title: str | None, text: str, **extra: object) -> str:
    record: dict[str, object] = {"_id": doc_id, "text": text}
    if title is not None:
        record["title"] = title
    record.update(extra)
    return json.dumps(record)


def load(text: str) -> list[RawItem]:
    loader = SciFactLoader()
    return loader.load(Path("corpus.jsonl"), text.encode("utf-8"))


def test_parses_multiple_items_in_order() -> None:
    data = line("1", "First", "alpha text") + "\n" + line("2", "Second", "beta text") + "\n"
    items = load(data)
    assert len(items) == 2
    first, second = items
    assert first.canonical_source == "scifact://1"
    assert first.loaded.title == "First"
    assert first.loaded.body == "alpha text"
    assert second.canonical_source == "scifact://2"


def test_missing_title_is_none() -> None:
    items = load(line("9", None, "no title here"))
    assert items[0].loaded.title is None


def test_empty_title_is_none() -> None:
    items = load(line("9", "", "empty title"))
    assert items[0].loaded.title is None


def test_authors_metadata_becomes_author() -> None:
    data = line("3", "T", "body", metadata={"authors": ["Ann", "Bo"], "venue": "Nature"})
    items = load(data)
    assert items[0].loaded.author == "Ann, Bo"


def test_blank_lines_skipped() -> None:
    data = line("1", "A", "x") + "\n\n\n" + line("2", "B", "y") + "\n"
    assert len(load(data)) == 2


def test_invalid_json_raises_with_line_number() -> None:
    data = line("1", "A", "x") + "\n{not json}\n"
    with pytest.raises(ExtractionError, match=":2:"):
        load(data)


def test_missing_id_raises() -> None:
    with pytest.raises(ExtractionError, match="_id"):
        load(json.dumps({"text": "orphan"}))


def test_missing_text_raises() -> None:
    with pytest.raises(ExtractionError, match="text"):
        load(json.dumps({"_id": "5"}))


def test_numeric_id_normalized_to_string() -> None:
    items = load(json.dumps({"_id": 3127348, "text": "t"}))
    assert items[0].canonical_source == "scifact://3127348"


def test_can_load_and_kind() -> None:
    loader = SciFactLoader()
    assert loader.content_kind is ContentKind.JSONL
    assert loader.source_system == "scifact"
    assert loader.can_load(Path("a.jsonl"))
    assert not loader.can_load(Path("a.json"))
