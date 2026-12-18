"""Benchmark data format: queries, graded qrels and runs (Phase 5).

The normative spec is ``docs/evaluation.md`` (ADR 012 section 1): three
JSONL record types, one JSON object per line -

- queries: ``{"query_id": str, "text": str}``
- qrels:   ``{"query_id": str, "doc_id": str, "relevance": int >= 0}``
- runs:    ``{"query_id": str, "doc_id": str, "rank": int >= 1,
  "score": float}``

Validation is strict and loud: every problem raises
:class:`BenchmarkFormatError` naming the file, the line number and the
field, so a malformed benchmark never fails silently. Duplicate rules
(ADR 012 section 3): duplicate ``query_id`` in a queries file and
duplicate ``(query_id, doc_id)`` in a qrels file are errors; duplicate
documents in a *run* are legal here (the metrics layer keeps the best
rank and drops the rest).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

__all__ = [
    "BenchmarkFormatError",
    "QrelRecord",
    "QueryRecord",
    "RunRecord",
    "load_qrels",
    "load_queries",
    "load_runs",
    "qrels_by_query",
    "write_qrels",
    "write_queries",
    "write_runs",
]


class BenchmarkFormatError(ValueError):
    """A benchmark file violates ``docs/evaluation.md``.

    The message always names the file, the 1-based line number and the
    offending field.
    """


@dataclass(frozen=True, slots=True)
class QueryRecord:
    """One benchmark query: a stable id and its text."""

    query_id: str
    text: str


@dataclass(frozen=True, slots=True)
class QrelRecord:
    """One graded relevance judgment.

    ``relevance`` is an integer >= 0; 0 means "judged, not relevant".
    """

    query_id: str
    doc_id: str
    relevance: int


@dataclass(frozen=True, slots=True)
class RunRecord:
    """One ranked retrieval result: document ``rank`` for a query.

    ``rank`` is 1-based; ``score`` is the method's score (any float).
    """

    query_id: str
    doc_id: str
    rank: int
    score: float


def load_queries(path: Path) -> tuple[QueryRecord, ...]:
    """Read a queries JSONL file; blank lines are skipped."""
    records: list[QueryRecord] = []
    seen: set[str] = set()
    for record, lineno in _iter_records(path):
        query_id = _text_field(path, record, "query_id", lineno)
        text = _text_field(path, record, "text", lineno)
        if query_id in seen:
            raise BenchmarkFormatError(f"{path}:{lineno}: duplicate query_id {query_id!r}")
        seen.add(query_id)
        records.append(QueryRecord(query_id=query_id, text=text))
    return tuple(records)


def load_qrels(path: Path) -> tuple[QrelRecord, ...]:
    """Read a qrels JSONL file; blank lines are skipped."""
    records: list[QrelRecord] = []
    seen: set[tuple[str, str]] = set()
    for record, lineno in _iter_records(path):
        query_id = _text_field(path, record, "query_id", lineno)
        doc_id = _text_field(path, record, "doc_id", lineno)
        relevance = _int_field(path, record, "relevance", lineno, minimum=0)
        if (query_id, doc_id) in seen:
            raise BenchmarkFormatError(
                f"{path}:{lineno}: duplicate judgment for query {query_id!r}, doc {doc_id!r}"
            )
        seen.add((query_id, doc_id))
        records.append(QrelRecord(query_id=query_id, doc_id=doc_id, relevance=relevance))
    return tuple(records)


def load_runs(path: Path) -> tuple[RunRecord, ...]:
    """Read a runs JSONL file; blank lines are skipped.

    Duplicate ``(query_id, doc_id)`` pairs are *allowed* (ADR 012
    section 3): the metrics layer keeps the best rank and drops the rest.
    """
    records: list[RunRecord] = []
    for record, lineno in _iter_records(path):
        query_id = _text_field(path, record, "query_id", lineno)
        doc_id = _text_field(path, record, "doc_id", lineno)
        rank = _int_field(path, record, "rank", lineno, minimum=1)
        score = _number_field(path, record, "score", lineno)
        records.append(RunRecord(query_id=query_id, doc_id=doc_id, rank=rank, score=score))
    return tuple(records)


def qrels_by_query(qrels: Iterable[QrelRecord]) -> dict[str, dict[str, int]]:
    """Group judgments as ``{query_id: {doc_id: relevance}}``."""
    grouped: dict[str, dict[str, int]] = {}
    for qrel in qrels:
        grouped.setdefault(qrel.query_id, {})[qrel.doc_id] = qrel.relevance
    return grouped


def write_queries(path: Path, queries: Iterable[QueryRecord]) -> None:
    """Write query records as JSONL in the given order (parent mkdir'd)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for query in queries:
            payload: Mapping[str, object] = {"query_id": query.query_id, "text": query.text}
            handle.write(json.dumps(payload, sort_keys=True) + "\n")


def write_qrels(path: Path, qrels: Iterable[QrelRecord]) -> None:
    """Write relevance judgments as JSONL in the given order (parent mkdir'd)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for qrel in qrels:
            payload: Mapping[str, object] = {
                "query_id": qrel.query_id,
                "doc_id": qrel.doc_id,
                "relevance": qrel.relevance,
            }
            handle.write(json.dumps(payload, sort_keys=True) + "\n")


def write_runs(path: Path, runs: Iterable[RunRecord]) -> None:
    """Write run records as JSONL in the given order (parent mkdir'd)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for run in runs:
            payload: Mapping[str, object] = {
                "query_id": run.query_id,
                "doc_id": run.doc_id,
                "rank": run.rank,
                "score": run.score,
            }
            handle.write(json.dumps(payload, sort_keys=True) + "\n")


# --- internals ---------------------------------------------------------------------


def _iter_records(path: Path) -> Iterable[tuple[Mapping[str, object], int]]:
    """Yield ``(record, line_number)`` for every non-blank JSON line."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BenchmarkFormatError(f"{path}: cannot read file ({exc})") from exc
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise BenchmarkFormatError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from exc
        if not isinstance(record, dict):
            raise BenchmarkFormatError(f"{path}:{lineno}: expected a JSON object")
        yield record, lineno


def _text_field(path: Path, record: Mapping[str, object], name: str, lineno: int) -> str:
    value = record.get(name)
    if not isinstance(value, str) or not value:
        raise BenchmarkFormatError(
            f"{path}:{lineno}: missing or invalid {name!r} (expected non-empty string)"
        )
    return value


def _int_field(
    path: Path, record: Mapping[str, object], name: str, lineno: int, *, minimum: int
) -> int:
    value = record.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise BenchmarkFormatError(
            f"{path}:{lineno}: invalid {name!r} (expected integer >= {minimum}, got {value!r})"
        )
    return value


def _number_field(path: Path, record: Mapping[str, object], name: str, lineno: int) -> float:
    value = record.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BenchmarkFormatError(
            f"{path}:{lineno}: invalid {name!r} (expected number, got {value!r})"
        )
    if not math.isfinite(float(value)):
        raise BenchmarkFormatError(f"{path}:{lineno}: invalid {name!r} (expected a finite number)")
    return float(value)
