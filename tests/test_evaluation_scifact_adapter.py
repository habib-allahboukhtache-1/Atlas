"""Tests for the SciFact claims -> benchmark adapter (docs/evaluation.md section 6).

Synthetic claim files only - the real dataset is never committed and
never needed here. The mapping is pinned exactly: query_id
``scifact-<split>-<id>``, query text = claim text, one qrel per
evidence doc with at least one annotation, relevance 1, doc id
``scifact://<evidence-doc-id>`` (the Phase 1 loader's canonical source
scheme, so qrels join the ingested corpus by construction).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from atlas.evaluation.data import BenchmarkFormatError, load_qrels, load_queries
from atlas.evaluation.scifact_adapter import build_benchmark

if TYPE_CHECKING:
    from pathlib import Path


def _claim(claim_id: int, text: str, evidence: dict[str, object]) -> str:
    return json.dumps({"id": claim_id, "claim": text, "evidence": evidence})


def _write_claims(tmp_path: Path, lines: list[str], name: str = "claims.jsonl") -> Path:
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_mapping_rules_on_synthetic_claims(tmp_path: Path) -> None:
    claims = _write_claims(
        tmp_path,
        [
            # Two evidence docs, one with two annotations, one empty list.
            _claim(
                7,
                "Aspirin reduces fever.",
                {"111": [{"label": "SUPPORT"}], "222": []},
            ),
            # No evidence at all: query kept, no qrels.
            _claim(8, "Unjudgeable claim.", {}),
        ],
    )
    out_dir = tmp_path / "benchmark"
    counts = build_benchmark(claims, out_dir, split="train")

    assert counts.queries == 2
    assert counts.qrels == 1
    assert counts.claims_without_evidence == 1

    queries = load_queries(out_dir / "queries_train.jsonl")
    assert [(q.query_id, q.text) for q in queries] == [
        ("scifact-train-7", "Aspirin reduces fever."),
        ("scifact-train-8", "Unjudgeable claim."),
    ]
    qrels = load_qrels(out_dir / "qrels_train.jsonl")
    assert [(r.query_id, r.doc_id, r.relevance) for r in qrels] == [
        ("scifact-train-7", "scifact://111", 1)
    ]


def test_split_names_the_files_and_ids(tmp_path: Path) -> None:
    claims = _write_claims(tmp_path, [_claim(1, "x", {"9": [{"label": "CONTRADICT"}]})])
    build_benchmark(claims, tmp_path / "out", split="dev")
    assert (tmp_path / "out" / "queries_dev.jsonl").exists()
    assert (tmp_path / "out" / "qrels_dev.jsonl").exists()
    query = load_queries(tmp_path / "out" / "queries_dev.jsonl")[0]
    assert query.query_id == "scifact-dev-1"


def test_bad_lines_fail_loudly_with_line_numbers(tmp_path: Path) -> None:
    cases = [
        ('{"id": "not-an-int", "claim": "x", "evidence": {}}', "id"),
        ('{"id": 2, "claim": "", "evidence": {}}', "claim"),
        ('{"id": 3, "claim": "x", "evidence": []}', "evidence"),
        ('{"id": 4, "claim": "x", "evidence": {"111": "not-a-list"}}', "evidence"),
        ('{"claim": "no id", "evidence": {}}', "id"),
    ]
    for line, field in cases:
        claims = _write_claims(tmp_path, [_claim(1, "ok", {}), line], name=f"c{field}.jsonl")
        with pytest.raises(BenchmarkFormatError, match=field):
            build_benchmark(claims, tmp_path / f"out-{field}", split="train")


def test_error_names_file_and_line(tmp_path: Path) -> None:
    claims = _write_claims(tmp_path, [_claim(1, "ok", {}), '{"id": 2}'])
    with pytest.raises(BenchmarkFormatError, match=r"claims\.jsonl:2"):
        build_benchmark(claims, tmp_path / "out", split="train")


def test_duplicate_claim_ids_are_rejected(tmp_path: Path) -> None:
    claims = _write_claims(tmp_path, [_claim(1, "a", {}), _claim(1, "b", {})])
    with pytest.raises(BenchmarkFormatError, match="duplicate"):
        build_benchmark(claims, tmp_path / "out", split="train")


def test_bool_ids_rejected(tmp_path: Path) -> None:
    # JSON true parses as bool in Python; bool is not a valid claim id.
    claims = _write_claims(tmp_path, ['{"id": true, "claim": "x", "evidence": {}}'])
    with pytest.raises(BenchmarkFormatError, match="id"):
        build_benchmark(claims, tmp_path / "out", split="train")
