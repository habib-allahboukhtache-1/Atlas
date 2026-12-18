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

__all__ = [
    "BenchmarkFormatError",
    "QrelRecord",
    "QueryRecord",
    "RunRecord",
    "load_qrels",
    "load_queries",
    "load_runs",
    "qrels_by_query",
    "write_runs",
]
