"""Download and verify the SciFact benchmark (SOURCES.md, ADR 002).

The dataset is never committed (git-ignored under ``data/``). The
tarball is verified against the SHA-256 and byte size recorded in
SOURCES.md before extraction; a mismatch is a hard error. Extraction is
idempotent: an already-extracted ``data/corpus.jsonl`` is left alone
unless ``--force`` is given.

Usage::

    python scripts/download_benchmark.py [--data-dir data/benchmarks/scifact] [--force]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

BENCHMARK = "scifact"
URL = "https://scifact.s3-us-west-2.amazonaws.com/release/latest/data.tar.gz"
EXPECTED_SIZE = 3_115_079
EXPECTED_SHA256 = "11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be"
TARBALL_NAME = "data.tar.gz"
CORPUS_FILE = "data/corpus.jsonl"  # relative to --data-dir; existence = extracted


class DownloadError(RuntimeError):
    """Download, checksum or extraction failure."""


def sha256_of(path: Path, *, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file(path: Path, *, expected_size: int, expected_sha256: str) -> None:
    """Raise ``DownloadError`` unless size and SHA-256 both match."""
    if not path.exists():
        raise DownloadError(f"{path}: file missing")
    size = path.stat().st_size
    if size != expected_size:
        raise DownloadError(f"{path}: size {size} != expected {expected_size}")
    actual = sha256_of(path)
    if actual != expected_sha256:
        raise DownloadError(f"{path}: SHA-256 {actual} != expected {expected_sha256}")


def download(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {url} -> {dest}")
    try:
        urllib.request.urlretrieve(url, partial)  # fixed https URL constant above
        partial.replace(dest)
    except OSError as exc:
        raise DownloadError(f"download failed: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    return dest


def extract(tarball: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    print(f"extracting {tarball.name} -> {dest_dir}")
    with tarfile.open(tarball, "r:gz") as tar:
        tar.extractall(dest_dir, filter="data")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=str, default="data/benchmarks/scifact")
    parser.add_argument("--force", action="store_true", help="re-download even if present")
    args = parser.parse_args(argv)

    data_dir = Path(str(args.data_dir))
    tarball = data_dir / TARBALL_NAME
    corpus = data_dir / CORPUS_FILE

    if args.force or not tarball.exists():
        download(URL, tarball)
    verify_file(tarball, expected_size=EXPECTED_SIZE, expected_sha256=EXPECTED_SHA256)
    print(f"verified: {tarball.name} ({EXPECTED_SIZE:,} bytes, sha256 {EXPECTED_SHA256[:16]}...)")

    if args.force or not corpus.exists():
        extract(tarball, data_dir)
    else:
        print(f"already extracted: {corpus} exists (use --force to redo)")
    print(f"{BENCHMARK} benchmark ready at {data_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
