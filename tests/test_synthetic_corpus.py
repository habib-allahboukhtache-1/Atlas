"""Synthetic benchmark corpus generator (Phase 10): determinism contract."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from atlas.evaluation.synthetic import generate_corpus

if TYPE_CHECKING:
    from pathlib import Path


def test_same_seed_is_byte_identical(tmp_path: Path) -> None:
    first, bytes_a = generate_corpus(tmp_path / "a", 50, seed=42)
    second, bytes_b = generate_corpus(tmp_path / "b", 50, seed=42)
    assert first.read_bytes() == second.read_bytes()
    assert bytes_a == bytes_b


def test_different_seed_differs(tmp_path: Path) -> None:
    first, _ = generate_corpus(tmp_path / "a", 20, seed=1)
    second, _ = generate_corpus(tmp_path / "b", 20, seed=2)
    assert first.read_bytes() != second.read_bytes()


def test_shape_is_valid_scifact_jsonl(tmp_path: Path) -> None:
    path, total = generate_corpus(tmp_path, 10)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 10
    for n, line in enumerate(lines):
        record = json.loads(line)
        assert record["doc_id"] == f"syn-{n:06d}"
        assert record["title"]
        assert 40 <= len(record["text"].split()) <= 300
    assert total == sum(len(line.encode("utf-8")) + 1 for line in lines)


def test_invalid_size_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="size"):
        generate_corpus(tmp_path, 0)
