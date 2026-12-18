"""End-to-end CLI tests for ``atlas eval run`` / ``atlas eval compare``.

Same throwaway-SQLite pattern as tests/test_cli.py: real ingest, real
rebuild-index, real eval - the whole production path on the committed
fixture benchmark.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from atlas.cli import main
from tests.evaluation_support import FIXTURE_DIR

BM25_TOML = """\
dataset = "fixture"
benchmark_dir = "FIXTURE"
split = "dev"
method = "bm25"
k = 10

[latency]
warmup = 1
repeats = 2
"""

TFIDF_TOML = """\
dataset = "fixture"
benchmark_dir = "FIXTURE"
split = "dev"
method = "tfidf"
k = 10
"""


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Migrated throwaway SQLite DB, tmp cwd (see tests/test_cli.py)."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ATLAS_STORAGE__DATABASE_URL", "sqlite:///meta.sqlite")
    repo_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", "sqlite:///meta.sqlite")
    command.upgrade(cfg, "head")
    return tmp_path


def _write_config(cli_env: Path, name: str, template: str) -> Path:
    path = cli_env / name
    path.write_text(template.replace("FIXTURE", FIXTURE_DIR.as_posix()), encoding="utf-8")
    return path


def test_eval_run_end_to_end(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["ingest", str(FIXTURE_DIR / "corpus.jsonl")]) == 0
    capsys.readouterr()
    assert main(["rebuild-index"]) == 0
    capsys.readouterr()

    config = _write_config(cli_env, "eval.toml", BM25_TOML)
    out_dir = cli_env / "reports"
    assert main(["eval", "run", "--config", str(config), "--out", str(out_dir)]) == 0
    out = capsys.readouterr().out
    assert "method=bm25" in out
    assert "failures: 0" in out

    report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    assert report["config"]["method"] == "bm25"
    assert report["failures"] == 0
    ndcg = report["summary"]["ndcg_at_k"]["mean"]
    assert ndcg is not None and ndcg > 0.5
    assert (out_dir / "report.md").exists()
    assert (out_dir / "runs.jsonl").stat().st_size > 0


def test_eval_compare_end_to_end(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["ingest", str(FIXTURE_DIR / "corpus.jsonl")]) == 0
    capsys.readouterr()
    assert main(["rebuild-index"]) == 0
    capsys.readouterr()

    config_a = _write_config(cli_env, "a.toml", BM25_TOML)
    config_b = _write_config(cli_env, "b.toml", TFIDF_TOML)
    out_dir = cli_env / "compare-out"
    assert (
        main(
            [
                "eval",
                "compare",
                "--config-a",
                str(config_a),
                "--config-b",
                str(config_b),
                "--out",
                str(out_dir),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "paired queries" in out
    assert "winner:" in out

    data = json.loads((out_dir / "compare.json").read_text(encoding="utf-8"))
    assert data["metric"] == "ndcg@10"
    assert data["a"]["method"] == "bm25"
    assert data["b"]["method"] == "tfidf"
    assert len(data["deltas"]) == 6
    assert 0.0 <= data["p_value"] <= 1.0
    assert data["winner"] in ("a", "b", "tie")
    assert (out_dir / "compare.md").exists()


def test_eval_run_rejects_invalid_config(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = cli_env / "bad.toml"
    bad.write_text("k = 0\n", encoding="utf-8")
    assert main(["eval", "run", "--config", str(bad)]) == 2
    assert "invalid eval config" in capsys.readouterr().err


def test_eval_compare_rejects_mismatched_k(cli_env: Path) -> None:
    a = _write_config(cli_env, "a.toml", BM25_TOML)
    b = _write_config(cli_env, "b.toml", TFIDF_TOML.replace("k = 10", "k = 5"))
    assert main(["eval", "compare", "--config-a", str(a), "--config-b", str(b)]) == 2


def test_eval_run_unknown_metric(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _write_config(cli_env, "eval.toml", BM25_TOML)
    assert main(["eval", "run", "--config", str(config), "--metric", "f1"]) == 2
    assert "unknown metric" in capsys.readouterr().err
