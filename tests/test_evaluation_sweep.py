"""Tests for parameter sweeps (Phase 5, ADR 012 section 9).

The structural train/dev guarantee gets its own test: a sweep tuned on
``train`` must produce identical cells whether or not a ``dev`` split
(with poisoned qrels) exists next to it, because only
``queries_<split>.jsonl`` / ``qrels_<split>.jsonl`` are ever opened.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, TypeAlias

import pytest
import sqlalchemy as sa

from atlas.evaluation.sweep import (
    SweepGrid,
    render_heatmap_png,
    run_sweep,
    sweep_table_md,
)
from atlas.indexing.index import Index
from atlas.indexing.rebuild import rebuild_index
from atlas.ingestion.content_store import ContentStore
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.pipeline import IngestionPipeline
from atlas.ingestion.schema import metadata
from atlas.ingestion.store import SqlDocumentStore

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterator

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = REPO_ROOT / "benchmarks" / "fixture"

Built: TypeAlias = "tuple[Index, dict[uuid.UUID, str]]"


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Built]:
    """Same real stack as the runner tests: pipeline + rebuilt index."""
    from atlas.evaluation.runner import canonical_sources_by_uuid

    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    root = tmp_path_factory.mktemp("sweep")
    content = ContentStore(root / "content")
    pipeline = IngestionPipeline(store, content, default_loaders())
    report = pipeline.ingest_path(FIXTURE_DIR / "corpus.jsonl")
    assert report.ok, report.summary()
    index_dir = root / "index"
    rebuild_index(store, content, index_dir)
    yield Index(index_dir), canonical_sources_by_uuid(store)
    engine.dispose()


# --- grids ---------------------------------------------------------------------------------


def test_k1_b_grid_evaluates_every_cell(built: Built) -> None:
    index, doc_ids = built
    grid = SweepGrid(k1_values=(0.5, 1.5), b_values=(0.25, 0.75))
    report = run_sweep(
        index=index,
        doc_id_by_uuid=doc_ids,
        benchmark_dir=FIXTURE_DIR,
        split="train",
        grid=grid,
    )
    assert report.mode == "k1_b"
    assert report.method == "bm25"
    assert len(report.cells) == 4
    assert all(cell.metric_mean is not None for cell in report.cells)
    assert report.best is not None
    # Params are sorted and complete for every cell.
    for cell in report.cells:
        assert dict(cell.params).keys() == {"k1", "b"}


def test_single_value_grid_defaults_the_other_axis(built: Built) -> None:
    index, doc_ids = built
    report = run_sweep(
        index=index,
        doc_id_by_uuid=doc_ids,
        benchmark_dir=FIXTURE_DIR,
        split="train",
        grid=SweepGrid(k1_values=(1.2,)),
    )
    assert len(report.cells) == 1
    assert dict(report.cells[0].params) == {"k1": 1.2, "b": 0.75}


def test_field_weights_grid_uses_bm25f(built: Built) -> None:
    index, doc_ids = built
    grid = SweepGrid(
        field_weights_values=(
            {"title": 2.0, "body": 1.0},
            {"title": 5.0, "body": 0.5},
        )
    )
    report = run_sweep(
        index=index,
        doc_id_by_uuid=doc_ids,
        benchmark_dir=FIXTURE_DIR,
        split="train",
        grid=grid,
    )
    assert report.mode == "field_weights"
    assert report.method == "bm25f"
    assert len(report.cells) == 2


def test_sweep_is_deterministic(built: Built) -> None:
    index, doc_ids = built
    grid = SweepGrid(k1_values=(0.7, 1.5), b_values=(0.5,))
    first = run_sweep(
        index=index, doc_id_by_uuid=doc_ids, benchmark_dir=FIXTURE_DIR, split="train", grid=grid
    )
    second = run_sweep(
        index=index, doc_id_by_uuid=doc_ids, benchmark_dir=FIXTURE_DIR, split="train", grid=grid
    )
    assert first == second


def test_grid_validation() -> None:
    with pytest.raises(ValueError, match="empty grid"):
        SweepGrid().mode()
    with pytest.raises(ValueError, match="not both"):
        SweepGrid(k1_values=(1.0,), field_weights_values=({"title": 1.0},)).mode()


def test_unknown_metric_rejected(built: Built) -> None:
    index, doc_ids = built
    with pytest.raises(ValueError, match="unknown metric"):
        run_sweep(
            index=index,
            doc_id_by_uuid=doc_ids,
            benchmark_dir=FIXTURE_DIR,
            split="train",
            grid=SweepGrid(k1_values=(1.0,)),
            metric="f1",
        )


# --- train/dev separation ----------------------------------------------------------------------


def test_sweep_on_train_never_reads_dev_qrels(built: Built, tmp_path: Path) -> None:
    # A copy of the train split next to a *poisoned* dev split: qrels
    # pointing at documents that do not exist and relevance 5 judgments.
    # If the sweep touched dev files, results would differ or crash.
    index, doc_ids = built
    grid = SweepGrid(k1_values=(0.5, 1.5), b_values=(0.75,))
    baseline = run_sweep(
        index=index, doc_id_by_uuid=doc_ids, benchmark_dir=FIXTURE_DIR, split="train", grid=grid
    )

    poisoned = tmp_path / "benchmark"
    poisoned.mkdir()
    for name in ("queries_train.jsonl", "qrels_train.jsonl"):
        shutil.copy(FIXTURE_DIR / name, poisoned / name)
    (poisoned / "queries_dev.jsonl").write_text(
        '{"query_id": "x", "text": "y"}\n', encoding="utf-8"
    )
    (poisoned / "qrels_dev.jsonl").write_text(
        '{"query_id": "x", "doc_id": "scifact://does-not-exist", "relevance": 5}\n',
        encoding="utf-8",
    )
    with_dev = run_sweep(
        index=index, doc_id_by_uuid=doc_ids, benchmark_dir=poisoned, split="train", grid=grid
    )
    (poisoned / "queries_dev.jsonl").unlink()
    (poisoned / "qrels_dev.jsonl").unlink()
    without_dev = run_sweep(
        index=index, doc_id_by_uuid=doc_ids, benchmark_dir=poisoned, split="train", grid=grid
    )

    assert with_dev.cells == baseline.cells
    assert without_dev.cells == baseline.cells


# --- rendering ----------------------------------------------------------------------------------


def test_table_marks_the_best_cell(built: Built) -> None:
    index, doc_ids = built
    report = run_sweep(
        index=index,
        doc_id_by_uuid=doc_ids,
        benchmark_dir=FIXTURE_DIR,
        split="train",
        grid=SweepGrid(k1_values=(0.5, 1.5), b_values=(0.75,)),
    )
    table = sweep_table_md(report)
    assert "**(best)**" in table
    assert table.count("\n| ") >= len(report.cells)
    best = report.best
    assert best is not None
    assert f"{best.metric_mean:.4f}" in table


def test_heatmap_png_is_written(built: Built, tmp_path: Path) -> None:
    matplotlib = pytest.importorskip("matplotlib")
    del matplotlib
    index, doc_ids = built
    report = run_sweep(
        index=index,
        doc_id_by_uuid=doc_ids,
        benchmark_dir=FIXTURE_DIR,
        split="train",
        grid=SweepGrid(k1_values=(0.5, 1.0, 1.5), b_values=(0.25, 0.75)),
    )
    path = render_heatmap_png(report, tmp_path / "heatmap.png")
    data = path.read_bytes()
    assert data.startswith(b"\x89PNG")
    assert len(data) > 1000


def test_heatmap_rejects_one_dimensional_modes(built: Built, tmp_path: Path) -> None:
    index, doc_ids = built
    report = run_sweep(
        index=index,
        doc_id_by_uuid=doc_ids,
        benchmark_dir=FIXTURE_DIR,
        split="train",
        grid=SweepGrid(field_weights_values=({"title": 2.0},)),
    )
    with pytest.raises(ValueError, match="k1_b"):
        render_heatmap_png(report, tmp_path / "no.png")
