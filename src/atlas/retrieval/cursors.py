"""Ownership-filtered merge of per-segment postings cursors (ADR 011 § 6).

A document may appear in several segments (re-adds shadow older copies).
:meth:`atlas.indexing.index.Index.winning_segment` names the single
segment position whose copy of a document is live; this module merges the
per-segment :class:`SegmentPostingsCursor` streams into one UUID-ordered
stream that only ever emits owned documents - a cursor for segment *i*
emits document *d* only when *i* is *d*'s winning segment, so shadowed
copies (with their stale positions) can never leak into results.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Sequence

    from atlas.indexing.segment import SegmentPostingsCursor
    from atlas.indexing.types import Posting


class OwnedPostingsCursor:
    """Merged, ownership-filtered view over one term's per-segment cursors.

    Every segment cursor yields postings in ordinal (UUID) order, so the
    merge repeatedly takes the smallest head across cursors: the output is
    globally UUID-sorted with each live document exactly once (each document
    has exactly one winning segment). Heads naming documents this view does
    not own - shadowed or tombstoned copies - are skipped during the merge
    refill.
    """

    def __init__(
        self,
        cursors: Sequence[tuple[int, SegmentPostingsCursor]],
        winning_segment: Callable[[uuid.UUID], int | None],
    ) -> None:
        pairs = list(cursors)
        self._positions = [position for position, _ in pairs]
        self._cursors = [cursor for _, cursor in pairs]
        self._winning = winning_segment
        self._heads: list[Posting | None] = []
        self._dirty = True

    def _refill(self) -> None:
        """Advance every cursor past documents its segment does not own."""
        if not self._dirty:
            return
        for position, cursor in zip(self._positions, self._cursors, strict=True):
            while (head := cursor.peek()) is not None and self._winning(head.doc) != position:
                cursor.advance()
        self._heads = [cursor.peek() for cursor in self._cursors]
        self._dirty = False

    def peek(self) -> Posting | None:
        """The smallest owned head across cursors, without consuming it."""
        self._refill()
        best: Posting | None = None
        for head in self._heads:
            if head is not None and (best is None or head.doc < best.doc):
                best = head
        return best

    def advance(self) -> None:
        """Consume the smallest owned head (a no-op once exhausted)."""
        head = self.peek()
        if head is None:
            return
        for cursor in self._cursors:
            current = cursor.peek()
            if current is not None and current.doc == head.doc:
                cursor.advance()
                break
        self._dirty = True

    def skip_to(self, target: uuid.UUID) -> None:
        """Reposition every segment cursor at the first document >= ``target``."""
        for cursor in self._cursors:
            cursor.skip_to(target)
        self._dirty = True

    def collect(self) -> list[Posting]:
        """Drain the remaining owned postings in UUID order."""
        result: list[Posting] = []
        while (posting := self.peek()) is not None:
            result.append(posting)
            self.advance()
        return result
