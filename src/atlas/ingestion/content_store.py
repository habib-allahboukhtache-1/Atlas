"""On-disk content store: raw bytes and cleaned text keyed by document ID.

PLAN.md Phase 1: "raw and cleaned content on disk, keyed by document ID" and
"Always keep the raw bytes."

Layout (relative to a root directory)::

    <root>/raw/<doc_id>/<n>.bin          original bytes, append-only by hash
    <root>/cleaned/<doc_id>.txt          cleaned main text (UTF-8)
    <root>/cleaned/<doc_id>.json         headings and extraction metadata
    <root>/cleaned/<doc_id>.tokens.json  analyzed token stream (Phase 2)

Files are written atomically (write to temp, then rename) so a crash never
leaves a half-written document.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import uuid

    from atlas.analysis.tokens import TokenStream

CLEANED_SUFFIX: Final = ".txt"
CLEANED_META_SUFFIX: Final = ".json"
TOKENS_SUFFIX: Final = ".tokens.json"
RAW_DIR: Final = "raw"
CLEANED_DIR: Final = "cleaned"


class ContentStore:
    """Stores and retrieves raw and cleaned content on the local filesystem."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    # -- raw bytes ----------------------------------------------------------

    def raw_path(self, doc_id: uuid.UUID) -> Path:
        return self.root / RAW_DIR / str(doc_id)

    def save_raw(self, doc_id: uuid.UUID, raw: bytes) -> Path:
        """Persist original bytes. Deterministic filename = content hash, so
        re-saving identical content is a no-op and different content from the
        same doc_id accumulates as distinct files (audit trail)."""
        from atlas.ingestion.hashing import content_hash

        digest = content_hash(raw)
        target_dir = self.raw_path(doc_id)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{digest}.bin"
        _atomic_write_bytes(target, raw)
        return target

    def load_raw(self, doc_id: uuid.UUID, digest: str) -> bytes:
        target = self.raw_path(doc_id) / f"{digest}.bin"
        return target.read_bytes()

    def list_raw(self, doc_id: uuid.UUID) -> list[Path]:
        directory = self.raw_path(doc_id)
        if not directory.is_dir():
            return []
        return sorted(directory.iterdir())

    # -- cleaned content ----------------------------------------------------

    def _cleaned_path(self, doc_id: uuid.UUID, suffix: str) -> Path:
        return self.root / CLEANED_DIR / f"{doc_id}{suffix}"

    def save_cleaned(self, doc_id: uuid.UUID, body: str, headings: list[str]) -> None:
        """Atomically write cleaned text plus a small metadata sidecar."""
        text_target = self._cleaned_path(doc_id, CLEANED_SUFFIX)
        meta_target = self._cleaned_path(doc_id, CLEANED_META_SUFFIX)
        meta_target.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(text_target, body.encode("utf-8"))
        _atomic_write_bytes(
            meta_target,
            json.dumps({"headings": headings}, ensure_ascii=False).encode("utf-8"),
        )

    def load_cleaned(self, doc_id: uuid.UUID) -> tuple[str, list[str]]:
        """Return (body, headings). Raises FileNotFoundError if absent."""
        body = self._cleaned_path(doc_id, CLEANED_SUFFIX).read_text(encoding="utf-8")
        meta_raw = self._cleaned_path(doc_id, CLEANED_META_SUFFIX).read_bytes()
        headings = json.loads(meta_raw)["headings"]
        assert isinstance(headings, list)
        return body, [str(h) for h in headings]

    def has_cleaned(self, doc_id: uuid.UUID) -> bool:
        return self._cleaned_path(doc_id, CLEANED_SUFFIX).exists()

    # -- analyzed tokens (Phase 2 sidecar) ------------------------------------

    def save_tokens(self, doc_id: uuid.UUID, stream: TokenStream) -> None:
        """Persist the analyzed token stream as a JSON sidecar.

        Wire format (deterministic, no external deps)::

            {"tokens": [{"text": ..., "position": ..., "start": ..., "end": ...}]}
        """
        target = self._cleaned_path(doc_id, TOKENS_SUFFIX)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "tokens": [
                {"text": t.text, "position": t.position, "start": t.start, "end": t.end}
                for t in stream
            ]
        }
        _atomic_write_bytes(
            target,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        )

    def load_tokens(self, doc_id: uuid.UUID) -> TokenStream:
        """Return the stored token stream. Raises FileNotFoundError if absent."""
        from atlas.analysis.tokens import Token, TokenStream

        raw = self._cleaned_path(doc_id, TOKENS_SUFFIX).read_bytes()
        payload = json.loads(raw)
        tokens = [
            Token(
                text=str(row["text"]),
                position=int(row["position"]),
                start=int(row["start"]),
                end=int(row["end"]),
            )
            for row in payload["tokens"]
        ]
        return TokenStream(tokens)

    def has_tokens(self, doc_id: uuid.UUID) -> bool:
        return self._cleaned_path(doc_id, TOKENS_SUFFIX).exists()


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    """Write bytes via a temp file in the same directory, then os.replace."""
    # mkdir only when missing: a syscall per write is measurable (Phase
    # 10 profile: 7,004 mkdir calls were 7.7 s of a 1k-doc ingest).
    if not target.parent.is_dir():
        target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
