"""CI quality regression gate (Phase 5, ADR 012 section 10).

A small committed fixture benchmark runs BM25 NDCG@10 in CI; if the
mean drops below the stored floor in
``benchmarks/fixture/quality_thresholds.json``, this test fails. The
floor was set below the measured value (0.9477 on 2026-12-19, after
ADR 013 query adaptation; 0.8199 before it) with headroom - it catches
real regressions, not noise. Large SciFact runs stay manual
(``make eval``); this gate is seconds, not minutes.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, TypeAlias

import pytest

from atlas.evaluation.runner import EvalConfig, load_split, run_evaluation
from tests.evaluation_support import FIXTURE_DIR, build_fixture_stack

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterator
    from pathlib import Path

    from atlas.indexing.index import Index

Built: TypeAlias = "tuple[Index, dict[uuid.UUID, str]]"


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Built]:
    stack = build_fixture_stack(tmp_path_factory.mktemp("quality"))
    yield stack.index, stack.doc_ids
    stack.dispose()


def _threshold(path: Path) -> float:
    data = json.loads(path.read_text(encoding="utf-8"))
    value = data["bm25_ndcg_at_10_min"]
    assert isinstance(value, (float, int))
    return float(value)


def test_bm25_ndcg_at_10_stays_above_the_floor(built: Built) -> None:
    index, doc_ids = built
    config = EvalConfig(
        dataset="fixture", benchmark_dir=FIXTURE_DIR, split="dev", method="bm25", k=10
    )
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    report = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=config
    )
    floor = _threshold(FIXTURE_DIR / "quality_thresholds.json")
    mean = report.summary.ndcg_at_k.mean
    assert mean is not None, "BM25 produced no NDCG values - the gate cannot pass"
    assert mean >= floor, (
        f"quality regression: BM25 NDCG@10 mean {mean:.4f} < floor {floor:.4f} "
        "(benchmarks/fixture/quality_thresholds.json)"
    )
