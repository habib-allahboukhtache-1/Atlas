"""Tests for the CLI entry point (Phase 1)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from atlas.cli import main


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A migrated throwaway SQLite DB and tmp data dir for the CLI.

    chdir avoids the Windows absolute-path quirks of the SQLite dialect.
    Running the real Alembic migration here means the CLI tests exercise
    the same schema-creation path production uses.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ATLAS_STORAGE__DATABASE_URL", "sqlite:///meta.sqlite")
    repo_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(repo_root / "alembic.ini"))
    # script_location resolves against cwd (now tmp_path): pin it absolutely.
    cfg.set_main_option("script_location", str(repo_root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", "sqlite:///meta.sqlite")
    command.upgrade(cfg, "head")
    return tmp_path


def test_cli_ingest_single_file_then_unchanged(
    cli_env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = cli_env / "note.md"
    doc.write_bytes(b"# Note\n\nBody text.\n")

    assert main(["ingest", str(doc)]) == 0
    out = capsys.readouterr().out
    assert "created" in out
    assert "unchanged=1" not in out

    assert main(["ingest", str(doc)]) == 0
    out = capsys.readouterr().out
    assert "unchanged" in out
    assert "created=0" in out


def test_cli_ingest_directory(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (cli_env / "corpus").mkdir()
    (cli_env / "corpus" / "a.md").write_bytes(b"# A\n")
    (cli_env / "corpus" / "b.txt").write_bytes(b"plain")

    assert main(["ingest", str(cli_env / "corpus")]) == 0
    out = capsys.readouterr().out
    assert "created=2" in out


def test_cli_failure_exits_nonzero(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = cli_env / "broken.pdf"
    bad.write_bytes(b"not a pdf")

    assert main(["ingest", str(bad)]) == 1
    out = capsys.readouterr().out
    assert "failed=1" in out


def test_cli_rebuild_index(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    corpus = cli_env / "corpus"
    corpus.mkdir()
    (corpus / "a.md").write_bytes(b"# A\n\nBody text about cats.\n")
    assert main(["ingest", str(corpus)]) == 0
    capsys.readouterr()

    # Default index dir: ATLAS_STORAGE__INDEX_DIR -> "indexes" under cwd.
    assert main(["rebuild-index"]) == 0
    out = capsys.readouterr().out
    assert "indexed: 1 document(s)" in out
    assert "skipped: 0" in out
    assert (cli_env / "indexes" / "manifest.json").exists()

    # Explicit --index-dir override works and a second run is idempotent.
    assert main(["rebuild-index", "--index-dir", str(cli_env / "custom")]) == 0
    out = capsys.readouterr().out
    assert "indexed: 1 document(s)" in out
    assert (cli_env / "custom" / "manifest.json").exists()
