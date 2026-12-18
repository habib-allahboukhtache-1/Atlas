"""Evaluation metrics and experiment runner (Phase 5).

Submodules (ADR 012): ``data`` (JSONL benchmark format), ``metrics``
(Precision/Recall/MRR/MAP/NDCG, from scratch), ``runner`` (config ->
report), ``stats`` (paired bootstrap + permutation tests), ``sweep``
(parameter grids with heatmaps).
"""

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
from atlas.evaluation.stats import (
    BootstrapResult,
    PermutationResult,
    paired_bootstrap_ci,
    sign_flip_permutation,
)
from atlas.evaluation.sweep import (
    SweepCell,
    SweepGrid,
    SweepReport,
    render_heatmap_png,
    run_sweep,
    sweep_table_md,
)

__all__ = [
    "BenchmarkFormatError",
    "BootstrapResult",
    "PermutationResult",
    "QrelRecord",
    "QueryRecord",
    "RunRecord",
    "SweepCell",
    "SweepGrid",
    "SweepReport",
    "load_qrels",
    "load_queries",
    "load_runs",
    "paired_bootstrap_ci",
    "qrels_by_query",
    "render_heatmap_png",
    "run_sweep",
    "sign_flip_permutation",
    "sweep_table_md",
    "write_runs",
]
