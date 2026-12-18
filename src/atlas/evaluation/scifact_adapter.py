"""SciFact claims -> benchmark format adapter (docs/evaluation.md section 6).

SciFact's ``claims_<split>.jsonl`` is not the ATLAS benchmark format;
this module converts it without touching the dataset:

- query_id = ``scifact-<split>-<claim-id>``, query text = claim text.
- Every claim becomes a query, even with empty ``evidence`` - such
  queries simply have no qrels and are excluded from undefined metrics
  (counted in reports, never hidden).
- One qrel per evidence doc id with at least one annotation,
  ``relevance = 1``, doc id ``scifact://<evidence-doc-id>`` - the
  Phase 1 loader's canonical source scheme, so qrels join the ingested
  corpus by construction.

Malformed lines raise :class:`BenchmarkFormatError` naming
``file:line:field`` - the build fails loudly instead of silently
dropping data.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from atlas.evaluation.data import (
    BenchmarkFormatError,
    QrelRecord,
    QueryRecord,
    write_qrels,
    write_queries,
)

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["SciFactBuildCounts", "build_benchmark", "query_id_for"]


@dataclass(frozen=True, slots=True)
class SciFactBuildCounts:
    """What one claims file produced (honesty: report, never hide)."""

    queries: int
    qrels: int
    claims_without_evidence: int


def query_id_for(split: str, claim_id: int) -> str:
    """Benchmark query id for one SciFact claim (docs/evaluation.md section 6)."""
    return f"scifact-{split}-{claim_id}"


def _parse_line(raw: str, *, path: Path, lineno: int) -> tuple[int, str, dict[str, list[Any]]]:
    try:
        record = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BenchmarkFormatError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from exc
    if not isinstance(record, dict):
        raise BenchmarkFormatError(f"{path}:{lineno}: expected a JSON object")
    claim_id = record.get("id")
    if not isinstance(claim_id, int) or isinstance(claim_id, bool):
        raise BenchmarkFormatError(f"{path}:{lineno}: 'id' must be an integer")
    text = record.get("claim")
    if not isinstance(text, str) or not text.strip():
        raise BenchmarkFormatError(f"{path}:{lineno}: 'claim' must be a non-empty string")
    evidence = record.get("evidence")
    if not isinstance(evidence, dict):
        raise BenchmarkFormatError(f"{path}:{lineno}: 'evidence' must be an object")
    annotations: dict[str, list[Any]] = {}
    for doc_id, labels in evidence.items():
        if not isinstance(doc_id, str) or not doc_id.strip():
            raise BenchmarkFormatError(f"{path}:{lineno}: evidence doc id must be a string")
        if not isinstance(labels, list):
            raise BenchmarkFormatError(
                f"{path}:{lineno}: evidence for doc {doc_id!r} must be a list"
            )
        annotations[doc_id] = labels
    return claim_id, text, annotations


def build_benchmark(claims_path: Path, out_dir: Path, *, split: str) -> SciFactBuildCounts:
    """Convert one SciFact claims file into ``queries_<split>``/``qrels_<split>``."""
    queries: list[QueryRecord] = []
    qrels: list[QrelRecord] = []
    seen_ids: set[int] = set()
    without_evidence = 0

    with claims_path.open(encoding="utf-8") as handle:
        for lineno, raw in enumerate(handle, start=1):
            if not raw.strip():
                continue
            claim_id, text, annotations = _parse_line(raw, path=claims_path, lineno=lineno)
            if claim_id in seen_ids:
                raise BenchmarkFormatError(f"{claims_path}:{lineno}: duplicate claim id {claim_id}")
            seen_ids.add(claim_id)
            queries.append(QueryRecord(query_id=query_id_for(split, claim_id), text=text))
            judged = False
            for doc_id, labels in annotations.items():
                if not labels:
                    continue  # evidence doc without annotations: not judged
                qrels.append(
                    QrelRecord(
                        query_id=query_id_for(split, claim_id),
                        doc_id=f"scifact://{doc_id}",
                        relevance=1,
                    )
                )
                judged = True
            if not judged:
                without_evidence += 1

    out_dir.mkdir(parents=True, exist_ok=True)
    write_queries(out_dir / f"queries_{split}.jsonl", queries)
    write_qrels(out_dir / f"qrels_{split}.jsonl", qrels)
    return SciFactBuildCounts(
        queries=len(queries), qrels=len(qrels), claims_without_evidence=without_evidence
    )
