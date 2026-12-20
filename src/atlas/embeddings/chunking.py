"""Document chunking for semantic retrieval (Phase 7, ADR 018).

Pure, deterministic splitting of a cleaned body into passages:

1. **Sections by headings first.** Each heading from the document
   model is located in the body with a forward-only search, so
   sections partition `[0, len(body))` - preamble (heading
   ``None``) followed by one section per found heading. A heading
   that does not occur verbatim is skipped (loaders normalize
   differently); coverage does not depend on headings being found.
2. **Length windows with overlap** inside each section:
   ``max_chars`` windows advanced by ``max_chars - overlap_chars``,
   ends snapped back to the last whitespace so words are not cut
   where a boundary exists. Chunks never cross section boundaries.

Invariants (pinned by tests): `body[chunk.start:chunk.end]` is
exactly `chunk.text`; every non-whitespace character is covered
by at least one chunk; chunk order and indexes are stable for
identical input.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from atlas.config import ChunkingConfig

__all__ = ["Chunk", "chunk_document"]


@dataclass(frozen=True, slots=True)
class Chunk:
    """One passage of a document, with exact source offsets."""

    doc_id: uuid.UUID
    index: int
    start: int
    end: int
    heading: str | None
    text: str

    @property
    def embed_text(self) -> str:
        """Text fed to the embedder: heading prefix keeps topic context."""
        if self.heading:
            return f"{self.heading}\n{self.text}"
        return self.text


def chunk_document(
    doc_id: uuid.UUID,
    body: str,
    headings: list[str],
    config: ChunkingConfig,
) -> tuple[Chunk, ...]:
    """Split one document body into chunks (ADR 018).

    Raises ``ValueError`` for nonsensical window settings
    (non-positive ``max_chars`` or overlap >= max_chars), so a bad
    config fails loudly instead of looping forever.
    """
    if config.max_chars <= 0:
        raise ValueError(f"max_chars must be positive, got {config.max_chars}")
    if config.overlap_chars >= config.max_chars:
        raise ValueError(
            f"overlap_chars ({config.overlap_chars}) must be < max_chars ({config.max_chars})"
        )

    chunks: list[Chunk] = []
    for heading, start, end in _sections(body, headings):
        for win_start, win_end in _windows(body, start, end, config):
            chunks.append(
                Chunk(
                    doc_id=doc_id,
                    index=len(chunks),
                    start=win_start,
                    end=win_end,
                    heading=heading,
                    text=body[win_start:win_end],
                )
            )
    return tuple(chunks)


def _sections(body: str, headings: list[str]) -> list[tuple[str | None, int, int]]:
    """Partition [0, len(body)) into (heading, start, end) sections."""
    found: list[tuple[str, int]] = []
    cursor = 0
    for heading in headings:
        if not heading:
            continue
        at = body.find(heading, cursor)
        if at >= 0:
            found.append((heading, at))
            cursor = at + len(heading)

    sections: list[tuple[str | None, int, int]] = []
    prev_heading: str | None = None
    prev_end = 0
    for heading, at in found:
        if at > prev_end:
            sections.append((prev_heading, prev_end, at))
        prev_heading = heading
        prev_end = at
    if prev_end < len(body) or not sections:
        sections.append((prev_heading, prev_end, len(body)))
    return [(heading, start, end) for heading, start, end in sections if end > start]


def _windows(body: str, start: int, end: int, config: ChunkingConfig) -> list[tuple[int, int]]:
    """Sliding windows over [start, end) with word-boundary snapping.

    The next window starts at ``win_end - overlap`` advanced to the
    next word boundary when one exists before ``win_end``; every
    fallback keeps `win_end - overlap < next < win_end` (or
    `next == win_end` at zero overlap) so windows overlap without
    gaps and always make progress.
    """
    windows: list[tuple[int, int]] = []
    cursor = start
    while cursor < end:
        win_end = min(cursor + config.max_chars, end)
        if win_end < end:
            snapped = _snap_end(body, cursor, win_end)
            if snapped > cursor:
                win_end = snapped
        windows.append((cursor, win_end))
        if win_end >= end:
            break
        if config.overlap_chars == 0:
            nxt = win_end
        else:
            raw = win_end - config.overlap_chars
            snapped_start = _snap_start(body, raw, win_end)
            nxt = snapped_start if raw < snapped_start < win_end else max(raw, cursor + 1)
        cursor = nxt if nxt > cursor else cursor + 1
    return windows


def _snap_end(body: str, start: int, end: int) -> int:
    """Last whitespace at or before ``end`` (exclusive slice end), if any."""
    for at in range(end - 1, start, -1):
        if body[at].isspace():
            return at
    return end


def _snap_start(body: str, start: int, limit: int) -> int:
    """Advance ``start`` past the next whitespace (start of next word)."""
    at = start
    while at < limit and not body[at].isspace():
        at += 1
    return at + 1 if at < limit else start
