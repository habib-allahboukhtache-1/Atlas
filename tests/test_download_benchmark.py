"""Tests for scripts/download_benchmark.py (no network needed).

The script is loaded by path (scripts/ is not a package); only the
pure verification logic is exercised here - the download itself is
verified for real by ``make eval``.
"""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "download_benchmark", REPO_ROOT / "scripts" / "download_benchmark.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script() -> Any:
    return _load_module()


def test_verify_file_accepts_matching_bytes(script: Any, tmp_path: Path) -> None:
    payload = b"atlas fixture bytes"
    path = tmp_path / "blob.bin"
    path.write_bytes(payload)
    script.verify_file(
        path,
        expected_size=len(payload),
        expected_sha256=hashlib.sha256(payload).hexdigest(),
    )


def test_verify_file_rejects_size_mismatch(script: Any, tmp_path: Path) -> None:
    path = tmp_path / "blob.bin"
    path.write_bytes(b"short")
    with pytest.raises(script.DownloadError, match="size"):
        script.verify_file(path, expected_size=99, expected_sha256="x" * 64)


def test_verify_file_rejects_hash_mismatch(script: Any, tmp_path: Path) -> None:
    path = tmp_path / "blob.bin"
    path.write_bytes(b"content")
    with pytest.raises(script.DownloadError, match="SHA-256"):
        script.verify_file(path, expected_size=7, expected_sha256="0" * 64)


def test_verify_file_rejects_missing(script: Any, tmp_path: Path) -> None:
    with pytest.raises(script.DownloadError, match="missing"):
        script.verify_file(tmp_path / "nope", expected_size=1, expected_sha256="x" * 64)


def test_constants_stay_in_sync_with_sources_md(script: Any) -> None:
    # SOURCES.md is the record of truth; the script must not drift from it.
    sources = (REPO_ROOT / "SOURCES.md").read_text(encoding="utf-8")
    assert script.EXPECTED_SHA256 in sources
    assert f"{script.EXPECTED_SIZE:,}" in sources
    assert script.URL in sources
