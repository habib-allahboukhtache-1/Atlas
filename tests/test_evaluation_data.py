"""Tests for the benchmark data format (Phase 5, ADR 012 section 1).

Every error message must name the file, the line number and the field -
a malformed benchmark must never fail silently or vaguely.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from atlas.evaluation.data import (
    BenchmarkFormatError,
    QrelRecord,
    QueryRecord,
    RunRecord,
    load_qrels,
    load_queries,
    load_runs,
    qrels_by_query,
    write_runs,
)

if TYPE_CHECKING:
    from pathlib import Path


def write_lines(path: Path, lines: list[str]) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def jsonl(**fields: object) -> str:
    return json.dumps(fields)


# --- queries -----------------------------------------------------------------------


def test_load_queries_preserves_order_and_fields(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "queries.jsonl",
        [jsonl(query_id="q1", text="cat sat"), "", jsonl(query_id="q2", text="dog")],
    )
    assert load_queries(path) == (
        QueryRecord(query_id="q1", text="cat sat"),
        QueryRecord(query_id="q2", text="dog"),
    )


def test_load_queries_empty_file(tmp_path: Path) -> None:
    assert load_queries(write_lines(tmp_path / "q.jsonl", [])) == ()


def test_load_queries_invalid_json_names_line(tmp_path: Path) -> None:
    path = write_lines(tmp_path / "q.jsonl", [jsonl(query_id="q1", text="ok"), "{oops"])
    with pytest.raises(BenchmarkFormatError, match=r":2: invalid JSON"):
        load_queries(path)


def test_load_queries_non_object_line(tmp_path: Path) -> None:
    path = write_lines(tmp_path / "q.jsonl", ["[1, 2]"])
    with pytest.raises(BenchmarkFormatError, match=r":1: expected a JSON object"):
        load_queries(path)


def test_load_queries_missing_text_names_field(tmp_path: Path) -> None:
    path = write_lines(tmp_path / "q.jsonl", [jsonl(query_id="q1")])
    with pytest.raises(BenchmarkFormatError, match=r":1: missing or invalid 'text'"):
        load_queries(path)


def test_load_queries_empty_query_id_rejected(tmp_path: Path) -> None:
    path = write_lines(tmp_path / "q.jsonl", [jsonl(query_id="", text="x")])
    with pytest.raises(BenchmarkFormatError, match="'query_id'"):
        load_queries(path)


def test_load_queries_duplicate_query_id_rejected(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "q.jsonl",
        [jsonl(query_id="q1", text="a"), jsonl(query_id="q1", text="b")],
    )
    with pytest.raises(BenchmarkFormatError, match=r":2: duplicate query_id 'q1'"):
        load_queries(path)


def test_load_queries_missing_file(tmp_path: Path) -> None:
    with pytest.raises(BenchmarkFormatError, match="cannot read"):
        load_queries(tmp_path / "nope.jsonl")


# --- qrels ------------------------------------------------------------------------


def test_load_qrels_fields_and_grouping(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "qrels.jsonl",
        [
            jsonl(query_id="q1", doc_id="d1", relevance=2),
            jsonl(query_id="q1", doc_id="d2", relevance=0),
            jsonl(query_id="q2", doc_id="d1", relevance=1),
        ],
    )
    qrels = load_qrels(path)
    assert qrels == (
        QrelRecord("q1", "d1", 2),
        QrelRecord("q1", "d2", 0),
        QrelRecord("q2", "d1", 1),
    )
    assert qrels_by_query(qrels) == {"q1": {"d1": 2, "d2": 0}, "q2": {"d1": 1}}


def test_load_qrels_negative_relevance_rejected(tmp_path: Path) -> None:
    path = write_lines(tmp_path / "qrels.jsonl", [jsonl(query_id="q1", doc_id="d1", relevance=-1)])
    with pytest.raises(BenchmarkFormatError, match=r":1: invalid 'relevance'"):
        load_qrels(path)


def test_load_qrels_bool_relevance_rejected(tmp_path: Path) -> None:
    # bool is a subclass of int: True must not sneak through as relevance 1.
    path = write_lines(
        tmp_path / "qrels.jsonl", [jsonl(query_id="q1", doc_id="d1", relevance=True)]
    )
    with pytest.raises(BenchmarkFormatError, match="'relevance'"):
        load_qrels(path)


def test_load_qrels_float_relevance_rejected(tmp_path: Path) -> None:
    path = write_lines(tmp_path / "qrels.jsonl", [jsonl(query_id="q1", doc_id="d1", relevance=1.5)])
    with pytest.raises(BenchmarkFormatError, match="'relevance'"):
        load_qrels(path)


def test_load_qrels_duplicate_judgment_rejected(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "qrels.jsonl",
        [
            jsonl(query_id="q1", doc_id="d1", relevance=1),
            jsonl(query_id="q1", doc_id="d1", relevance=0),
        ],
    )
    with pytest.raises(BenchmarkFormatError, match=r":2: duplicate judgment"):
        load_qrels(path)


# --- runs -------------------------------------------------------------------------


def test_run_round_trip_preserves_order_and_values(tmp_path: Path) -> None:
    runs = (
        RunRecord("q1", "d2", 1, 3.5),
        RunRecord("q1", "d1", 2, 1.25),
        RunRecord("q2", "d3", 1, 0.0),
    )
    path = tmp_path / "runs.jsonl"
    write_runs(path, runs)
    assert load_runs(path) == runs


def test_run_rank_zero_rejected(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "runs.jsonl", [jsonl(query_id="q1", doc_id="d1", rank=0, score=1.0)]
    )
    with pytest.raises(BenchmarkFormatError, match=r":1: invalid 'rank'"):
        load_runs(path)


def test_run_score_must_be_finite_number(tmp_path: Path) -> None:
    bad = write_lines(
        tmp_path / "runs.jsonl", [jsonl(query_id="q1", doc_id="d1", rank=1, score="x")]
    )
    with pytest.raises(BenchmarkFormatError, match="'score'"):
        load_runs(bad)
    nan = write_lines(
        tmp_path / "runs.jsonl", [jsonl(query_id="q1", doc_id="d1", rank=1, score=9e999)]
    )
    with pytest.raises(BenchmarkFormatError, match="finite"):
        load_runs(nan)


def test_run_integer_score_becomes_float(tmp_path: Path) -> None:
    path = write_lines(
        tmp_path / "runs.jsonl", [jsonl(query_id="q1", doc_id="d1", rank=1, score=2)]
    )
    (run,) = load_runs(path)
    assert run.score == 2.0 and isinstance(run.score, float)


def test_run_duplicate_documents_are_legal_at_load_time(tmp_path: Path) -> None:
    # ADR 012 section 3: duplicates may arrive from external sources;
    # the metrics layer keeps the best rank. The loader stays permissive.
    path = write_lines(
        tmp_path / "runs.jsonl",
        [
            jsonl(query_id="q1", doc_id="d1", rank=1, score=2.0),
            jsonl(query_id="q1", doc_id="d1", rank=2, score=1.0),
        ],
    )
    assert len(load_runs(path)) == 2
