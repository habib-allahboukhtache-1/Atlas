"""Parameter sweeps for tuning (Phase 5, ADR 012 section 9).

Two grid modes:

- ``k1 x b``: every BM25 parameter pair, evaluated with the ``bm25``
  method - the natural 2-D heatmap.
- ``field_weights``: a list of complete weight dicts, evaluated with
  ``bm25f`` - a 1-D table.

The sweep loads its queries/qrels through :func:`load_split`, i.e. only
``queries_<split>.jsonl`` / ``qrels_<split>.jsonl`` of the *named* split
are ever read: tuning on ``train`` structurally cannot see ``dev``
(docs/evaluation.md section 3). Each grid point is one
:func:`run_evaluation` call with warm-up 0 and a single measured run -
sweeps care about metric values, not latency.

Rendering: :func:`sweep_table_md` (markdown table, always available) and
:func:`render_heatmap_png` (2-D mode only; needs matplotlib, imported
lazily with a clear error when the ``eval`` extra is missing).
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from pydantic import BaseModel

from atlas.evaluation.runner import (
    EvalConfig,
    LatencyParams,
    RankingParams,
    load_split,
    run_evaluation,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping
    from pathlib import Path

    from atlas.evaluation.metrics import EvaluationSummary
    from atlas.indexing.index import Index

__all__ = [
    "SweepCell",
    "SweepGrid",
    "SweepReport",
    "render_heatmap_png",
    "run_sweep",
    "sweep_table_md",
]

METRIC_NAMES: dict[str, str] = {
    "ndcg": "ndcg_at_k",
    "precision": "precision_at_k",
    "recall": "recall_at_k",
    "map": "average_precision",
    "mrr": "reciprocal_rank",
}


class SweepGrid(BaseModel):
    """One grid mode per instance: either k1/b values or weight variants."""

    k1_values: tuple[float, ...] | None = None
    b_values: tuple[float, ...] | None = None
    field_weights_values: tuple[dict[str, float], ...] | None = None

    def mode(self) -> str:
        has_kb = self.k1_values is not None or self.b_values is not None
        has_fw = self.field_weights_values is not None
        if has_kb and has_fw:
            raise ValueError("grid must be either k1/b values or field_weights, not both")
        if has_kb:
            return "k1_b"
        if has_fw:
            return "field_weights"
        raise ValueError("empty grid: provide k1_values/b_values or field_weights_values")

    def points(self) -> list[dict[str, Any]]:
        """Parameter dicts, one per grid cell, in deterministic order."""
        match self.mode():
            case "field_weights":
                assert self.field_weights_values is not None
                return [dict(weights) for weights in self.field_weights_values]
            case "k1_b":
                k1s = self.k1_values if self.k1_values is not None else (1.5,)
                bs = self.b_values if self.b_values is not None else (0.75,)
                return [{"k1": k1, "b": b} for k1 in k1s for b in bs]
        raise AssertionError("unreachable")


@dataclass(frozen=True, slots=True)
class SweepCell:
    """One grid point's outcome. ``params`` is sorted for stable output."""

    params: tuple[tuple[str, float], ...]
    metric_mean: float | None

    def label(self) -> str:
        return ", ".join(f"{name}={value:g}" for name, value in self.params)


@dataclass(frozen=True, slots=True)
class SweepReport:
    """All cells of one sweep, plus the best cell (ties broken by params)."""

    mode: str
    metric: str  # e.g. "ndcg@10"
    split: str
    method: str
    k: int
    cells: tuple[SweepCell, ...]

    @property
    def best(self) -> SweepCell | None:
        scored = [cell for cell in self.cells if cell.metric_mean is not None]
        if not scored:
            return None
        return max(scored, key=lambda cell: (cell.metric_mean, tuple(-v for _, v in cell.params)))


def _metric_of(summary: EvaluationSummary, key: str) -> float | None:
    return cast("float | None", getattr(summary, key).mean)


def run_sweep(
    *,
    index: Index,
    doc_id_by_uuid: Mapping[uuid.UUID, str],
    benchmark_dir: Path,
    split: str,
    grid: SweepGrid,
    metric: str = "ndcg",
    method: str | None = None,
    k: int = 10,
) -> SweepReport:
    """Evaluate every grid point on one split; return the sweep report.

    ``method`` defaults to ``bm25`` for the k1/b mode and ``bm25f`` for
    the field-weights mode. Only the named split's files are read.
    """
    try:
        metric_key = METRIC_NAMES[metric]
    except KeyError:
        known = ", ".join(sorted(METRIC_NAMES))
        raise ValueError(f"unknown metric {metric!r}; known: {known}") from None
    mode = grid.mode()
    chosen_method = method or ("bm25" if mode == "k1_b" else "bm25f")
    queries, qrels = load_split(benchmark_dir, split)

    cells: list[SweepCell] = []
    for params in grid.points():
        if mode == "field_weights":
            ranking = RankingParams(field_weights=dict(params))
        else:
            ranking = RankingParams(k1=float(params["k1"]), b=float(params["b"]))
        config = EvalConfig(
            benchmark_dir=benchmark_dir,
            split=split,
            method=chosen_method,
            k=k,
            ranking=ranking,
            latency=LatencyParams(warmup=0, repeats=1),
        )
        report = run_evaluation(
            index=index,
            doc_id_by_uuid=doc_id_by_uuid,
            queries=queries,
            qrels=qrels,
            config=config,
        )
        cells.append(
            SweepCell(
                params=tuple(sorted((name, float(value)) for name, value in params.items())),
                metric_mean=_metric_of(report.summary, metric_key),
            )
        )
    return SweepReport(
        mode=mode,
        metric=f"{metric}@{k}" if metric in ("ndcg", "precision", "recall") else metric,
        split=split,
        method=chosen_method,
        k=k,
        cells=tuple(cells),
    )


def sweep_table_md(report: SweepReport) -> str:
    """Markdown table of every cell; the best cell is marked."""
    best = report.best
    lines = [
        f"# Sweep - {report.mode} grid, metric {report.metric} on '{report.split}' split",
        "",
        f"method: {report.method}, k = {report.k}, cells: {len(report.cells)}",
        "",
        "| " + " | ".join(name for name, _ in report.cells[0].params) + f" | {report.metric} |",
        "|" + "---|" * (len(report.cells[0].params) + 1),
    ]
    for cell in report.cells:
        values = " | ".join(f"{value:g}" for _, value in cell.params)
        mark = " **(best)**" if best is not None and cell is best else ""
        metric = "n/a" if cell.metric_mean is None else f"{cell.metric_mean:.4f}"
        lines.append(f"| {values} | {metric}{mark} |")
    lines.append("")
    return "\n".join(lines)


def render_heatmap_png(report: SweepReport, path: Path) -> Path:
    """2-D k1/b heatmap as PNG. Requires matplotlib (``pip install .[eval]``)."""
    if report.mode != "k1_b":
        raise ValueError(f"heatmaps need the k1_b mode, got {report.mode}")
    # Dynamic imports: matplotlib lives in the optional `eval` extra, so a
    # static import would break strict type-checking for CI installs that
    # only have `.[dev]` (ADR 012).
    try:
        matplotlib = importlib.import_module("matplotlib")
    except ImportError as exc:
        raise RuntimeError(
            'matplotlib is required for heatmaps; install the eval extra: pip install ".[eval]"'
        ) from exc
    matplotlib.use("Agg")
    plt = importlib.import_module("matplotlib.pyplot")

    k1s = sorted({dict(cell.params)["k1"] for cell in report.cells})
    bs = sorted({dict(cell.params)["b"] for cell in report.cells})
    # cell.params is a sorted tuple: (("b", b), ("k1", k1)).
    lookup = {cell.params: cell.metric_mean for cell in report.cells}
    matrix = [
        [
            value if value is not None else float("nan")
            for value in (lookup.get((("b", b), ("k1", k1))) for k1 in k1s)
        ]
        for b in bs
    ]
    fig, ax = plt.subplots(figsize=(1.2 * len(k1s) + 2, 1.0 * len(bs) + 2))
    image = ax.imshow(matrix, cmap="viridis", origin="lower")
    ax.set_xticks(range(len(k1s)), [f"{v:g}" for v in k1s])
    ax.set_yticks(range(len(bs)), [f"{v:g}" for v in bs])
    ax.set_xlabel("k1")
    ax.set_ylabel("b")
    ax.set_title(f"{report.metric} on '{report.split}' split ({report.method})")
    for i, b in enumerate(bs):
        for j, k1 in enumerate(k1s):
            value = lookup.get((("b", b), ("k1", k1)))
            if value is not None:
                ax.text(j, i, f"{value:.3f}", ha="center", va="center", color="white")
    fig.colorbar(image, ax=ax)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path
