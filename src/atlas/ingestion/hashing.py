"""Content hashing for idempotency and exact deduplication (Phase 1).

SHA-256 over the raw bytes. Deterministic by construction: the same bytes
always produce the same hex digest.
"""

from __future__ import annotations

import hashlib


def content_hash(raw: bytes) -> str:
    """SHA-256 hex digest of raw content bytes."""
    return hashlib.sha256(raw).hexdigest()
