"""End-to-end tests for the experiment runner (Phase 5, ADR 012).

Real stack everywhere: SQLite store, real content store, the ingestion
pipeline over the *committed* fixture benchmark corpus, a real rebuilt
index, and the registered methods. The fixture lives in
``benchmarks/fixture/`` and is never modified by these tests.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, TypeAlias

import pytest
import sqlalchemy as sa

from atlas.evaluation.data import QueryRecord, load_runs
from atlas.evaluation.methods import MethodRequest, RankedDoc, register_method
from atlas.evaluation.runner import (
    EvalConfig,
    EvaluationReport,
    RankingParams,
    canonical_sources_by_uuid,
    load_split,
    percentile,
    report_to_dict,
    run_evaluation,
    write_reports,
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
    """Ingest the committed fixture corpus and rebuild a real index."""
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    store = SqlDocumentStore(engine)
    root = tmp_path_factory.mktemp("eval")
    content = ContentStore(root / "content")
    pipeline = IngestionPipeline(store, content, default_loaders())
    report = pipeline.ingest_path(FIXTURE_DIR / "corpus.jsonl")
    assert report.ok, report.summary()
    assert report.counts().get("created") == 28
    index_dir = root / "index"
    rebuild = rebuild_index(store, content, index_dir)
    assert rebuild.num_docs == 28
    index = Index(index_dir)
    yield index, canonical_sources_by_uuid(store)
    engine.dispose()


@pytest.fixture
def config() -> EvalConfig:
    return EvalConfig(
        dataset="fixture",
        benchmark_dir=FIXTURE_DIR,
        split="dev",
        method="bm25",
        k=10,
    )


# --- config ---------------------------------------------------------------------------------


def test_config_toml_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "eval.toml"
    path.write_text(
        'dataset = "fixture"\n'
        'method = "bm25f"\n'
        "k = 5\n"
        'split = "train"\n'
        "\n[ranking]\nk1 = 0.9\nb = 0.4\n"
        "field_weights = { title = 3.0, body = 1.0 }\n"
        "\n[latency]\nwarmup = 1\nrepeats = 3\n",
        encoding="utf-8",
    )
    config = EvalConfig.from_toml(path)
    assert config.method == "bm25f"
    assert config.k == 5
    assert config.split == "train"
    ranking = config.ranking.to_ranking_config()
    assert ranking.k1 == 0.9 and ranking.b == 0.4
    assert ranking.field_weights is not None and ranking.field_weights.title == 3.0
    assert config.latency.warmup == 1 and config.latency.repeats == 3
    queries, qrels = config.split_files()
    assert queries.name == "queries_train.jsonl"
    assert qrels.name == "qrels_train.jsonl"


def test_config_rejects_bad_values(tmp_path: Path) -> None:
    path = tmp_path / "bad.toml"
    path.write_text("k = 0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid eval config"):
        EvalConfig.from_toml(path)


def test_config_rejects_unknown_weight_field(tmp_path: Path) -> None:
    config = EvalConfig(ranking=RankingParams(field_weights={"nosuchfield": 1.0}))
    with pytest.raises(ValueError, match="unknown field"):
        config.ranking.to_ranking_config()


def test_load_split_reads_committed_fixture() -> None:
    queries, qrels = load_split(FIXTURE_DIR, "dev")
    assert len(queries) == 6
    # Graded qrels: dev-1 has a relevance-2 and a relevance-1 judgment.
    assert qrels["fixture-dev-1"] == {"scifact://fixture-01": 2, "scifact://fixture-03": 1}
    train_queries, train_qrels = load_split(FIXTURE_DIR, "train")
    assert len(train_queries) == 10
    assert set(train_qrels) <= {q.query_id for q in train_queries}


# --- percentiles ------------------------------------------------------------------------------


def test_percentile_linear_interpolation() -> None:
    # Sorted [1, 2, 3, 4]: P50 position (4-1)*0.5 = 1.5 -> 2 + (3-2)*0.5 = 2.5.
    assert percentile([4.0, 1.0, 3.0, 2.0], 50) == 2.5
    # Single sample: every percentile is that sample.
    assert percentile([7.0], 99) == 7.0
    with pytest.raises(ValueError):
        percentile([], 50)
    with pytest.raises(ValueError):
        percentile([1.0], 101)


# --- end-to-end evaluation ----------------------------------------------------------------------


def test_full_run_on_fixture_produces_real_report(built: Built, config: EvalConfig) -> None:
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    report = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=config
    )

    # Every dev query produced metrics; the hand-designed fixture must
    # actually retrieve its relevant documents (real runs, real numbers).
    assert report.failures == 0
    assert len(report.per_query) == 6
    assert all(outcome.metrics is not None for outcome in report.per_query)
    assert report.summary.ndcg_at_k.mean is not None
    assert report.summary.ndcg_at_k.mean > 0.5, (
        f"fixture queries underperform: ndcg@10 mean = {report.summary.ndcg_at_k.mean}"
    )
    assert report.summary.precision_at_k.query_count == 6
    assert report.summary.ndcg_at_k.excluded_count == 0

    # Latency protocol: one LatencyStats per query with exactly `repeats`
    # timed runs (warmup excluded), and sane percentile ordering.
    for outcome in report.per_query:
        assert outcome.latency is not None
        assert outcome.latency.runs == config.latency.repeats
        assert outcome.latency.p50_ms <= outcome.latency.p95_ms <= outcome.latency.p99_ms
    assert report.latency.runs == 6 * config.latency.repeats

    # Stamps carry real provenance.
    assert report.stamps.index_num_docs == 28
    assert report.stamps.index_segments >= 1
    assert report.stamps.segment_format_version == 1
    assert report.stamps.git_commit != ""
    assert "T" in report.stamps.timestamp

    # The run maps benchmark doc ids back to canonical sources.
    dev6 = next(o for o in report.per_query if o.query_id == "fixture-dev-6")
    assert dev6.retrieved[0][0] == "scifact://fixture-21"


def test_same_config_gives_identical_metrics(built: Built, config: EvalConfig) -> None:
    # ADR 012 section 8: reproducibility is about metric values, not file
    # bytes (timestamps differ by design).
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    first = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=config
    )
    second = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=config
    )

    def metric_values(report: EvaluationReport) -> list[tuple[object, ...]]:
        return [
            (
                outcome.query_id,
                outcome.metrics.precision_at_k if outcome.metrics else None,
                outcome.metrics.recall_at_k if outcome.metrics else None,
                outcome.metrics.reciprocal_rank if outcome.metrics else None,
                outcome.metrics.average_precision if outcome.metrics else None,
                outcome.metrics.ndcg_at_k if outcome.metrics else None,
            )
            for outcome in report.per_query
        ]

    assert metric_values(first) == metric_values(second)
    # Timestamps differ or not - they are never compared; but the git
    # commit and dataset stamps must match.
    assert first.stamps.git_commit == second.stamps.git_commit
    assert first.stamps.dataset == second.stamps.dataset


def test_registered_stub_method_stands_in_for_phase_7(built: Built, config: EvalConfig) -> None:
    # The pluggability contract: a method registered by name - exactly
    # what Phase 7 will do for semantic/hybrid/rerank - is evaluated
    # with zero framework changes. The stub returns the qrels' own docs
    # in relevance order, so NDCG@10 must be exactly 1.0.
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    source_by_id = {source: doc for doc, source in doc_ids.items()}
    # The stub receives query *text*; map it back to the query id (the
    # fixture is tiny, so text is a valid key here).
    text_to_id = {query.text: query.query_id for query in queries}

    def oracle(request: MethodRequest) -> list[RankedDoc]:
        query_id = text_to_id[request.query]
        judged = qrels.get(query_id, {})
        ordered = sorted(judged, key=lambda doc_id: -judged[doc_id])
        return [RankedDoc(source_by_id[doc_id], 1.0) for doc_id in ordered]

    register_method("oracle-stub", oracle)
    stub_config = config.model_copy(update={"method": "oracle-stub"})
    report = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=stub_config
    )
    assert report.failures == 0
    assert report.summary.ndcg_at_k.mean == pytest.approx(1.0, abs=1e-12)


def test_failure_is_recorded_and_run_continues(built: Built, config: EvalConfig) -> None:
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    broken = (*queries, QueryRecord(query_id="broken", text="((unclosed"))
    report = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=broken, qrels=qrels, config=config
    )
    assert report.failures == 1
    failed = next(o for o in report.per_query if o.query_id == "broken")
    assert failed.error is not None and "QuerySyntaxError" in failed.error
    assert failed.metrics is None
    # Every other query still produced metrics.
    assert sum(1 for o in report.per_query if o.metrics is not None) == 6


# --- report writing -----------------------------------------------------------------------------


def test_write_reports_produces_json_runs_and_markdown(
    built: Built, config: EvalConfig, tmp_path: Path
) -> None:
    index, doc_ids = built
    queries, qrels = load_split(FIXTURE_DIR, config.split)
    report = run_evaluation(
        index=index, doc_id_by_uuid=doc_ids, queries=queries, qrels=qrels, config=config
    )
    json_path, runs_path, md_path = write_reports(report, tmp_path / "out")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["stamps"]["dataset"] == "fixture"
    assert data["failures"] == 0
    assert data["summary"]["ndcg_at_k"]["query_count"] == 6
    assert data["config"]["method"] == "bm25"
    assert report_to_dict(report)["per_query"][0]["query_id"]

    runs = load_runs(runs_path)
    # 6 queries x up to k results; every run record carries a canonical source id.
    assert runs
    assert all(run.doc_id.startswith("scifact://fixture-") for run in runs)

    markdown = md_path.read_text(encoding="utf-8")
    assert "# Evaluation report - fixture (dev split)" in markdown
    assert "| ndcg@10 |" in markdown
    assert "git commit:" in markdown
    assert "Best queries" in markdown


def test_canonical_sources_map_covers_fixture_corpus(built: Built) -> None:
    _index, doc_ids = built
    sources = set(doc_ids.values())
    assert "scifact://fixture-01" in sources
    assert len(sources) == 28
