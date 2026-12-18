"""Convert SciFact claims_train/dev into ATLAS benchmark files (ADR 002).

Reads ``data/benchmarks/scifact/data/claims_<split>.jsonl`` and writes
``data/benchmarks/scifact/benchmark/queries_<split>.jsonl`` +
``qrels_<split>.jsonl`` through the tested adapter
(:mod:`atlas.evaluation.scifact_adapter`). The unlabeled test split is
never touched. Run ``scripts/download_benchmark.py`` first.

Usage::

    python scripts/build_scifact_benchmark.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from atlas.evaluation.scifact_adapter import build_benchmark

if TYPE_CHECKING:
    from collections.abc import Sequence

SCIFACT_DATA = Path("data/benchmarks/scifact/data")
OUT_DIR = Path("data/benchmarks/scifact/benchmark")
SPLITS = ("train", "dev")  # test claims are unlabeled: never used


def main(argv: Sequence[str] | None = None) -> int:
    del argv  # no options; paths are the documented constants above
    for split in SPLITS:
        claims = SCIFACT_DATA / f"claims_{split}.jsonl"
        if not claims.exists():
            print(
                f"error: {claims} missing - run scripts/download_benchmark.py first",
                file=sys.stderr,
            )
            return 1
        counts = build_benchmark(claims, OUT_DIR, split=split)
        print(
            f"{split}: {counts.queries} queries, {counts.qrels} qrels, "
            f"{counts.claims_without_evidence} claims without evidence"
        )
    print(f"benchmark written to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
