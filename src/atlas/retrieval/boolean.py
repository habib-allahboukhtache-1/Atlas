"""Boolean and phrase evaluation over index postings (ADR 010, ADR 011 § 6).

Semantics:

- ``AND`` over single-token terms intersects **postings cursors** with skip
  pointers: the lagging head is repositioned with ``skip_to(leading.doc)``,
  which jumps whole 128-entry groups (index-format.md § 2). AND nodes with
  other operand shapes (``OR``/``NOT``/phrases/nested groups) fall back to
  intersecting recursively evaluated document sets - postings-level skip
  intersection only exists where postings lists exist.
- ``OR`` unions, ``NOT`` complements over the live document set.
- A term whose analysis is empty (stop-word-only) matches **no documents**;
  it is not an error (ADR 011 § 5). Query terms go through the *same*
  analyzer as indexing, so stems and stop words can never drift apart.
- Phrases use the ADR 010 § 4 order-preserving gap-deviation cost with the
  analyzed query stream's positions (stop-word gaps included on both sides).

Results are deterministic: :meth:`BooleanEvaluator.evaluate` returns matched
document UUIDs in ascending UUID order.
"""

from __future__ import annotations

import bisect
from typing import TYPE_CHECKING

from atlas.query.ast import AndQuery, NotQuery, OrQuery, PhraseQuery, Query, TermQuery
from atlas.retrieval.cursors import OwnedPostingsCursor

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from atlas.analysis.analyzer import Analyzer
    from atlas.indexing.index import Index
    from atlas.indexing.types import Posting


def phrase_matches(
    position_lists: Sequence[Sequence[int]],
    query_positions: Sequence[int],
    slop: int,
) -> bool:
    """Whether document positions can realize the phrase within ``slop``.

    The ADR 010 § 4 cost: one occurrence per term in query order, total
    absolute gap deviation ``sum |(p[i+1] - p[i]) - (q[i+1] - q[i])| <= slop``
    (the formula is written with Unicode math in the ADR itself). The search
    is exhaustive over occurrence combinations with two exact prunings - a
    single deviation above ``slop`` can never fit the total, and the running
    cost only grows - so the answer is never heuristic. ``position_lists[i]``
    must be sorted ascending (the index guarantees it).
    """
    if len(position_lists) != len(query_positions):
        raise ValueError("position lists and query positions must align")
    if not position_lists:
        return False

    def recurse(term_index: int, previous: int, cost: int) -> bool:
        if term_index == len(position_lists):
            return True
        positions = position_lists[term_index]
        if term_index == 0:
            # The first term anchors anywhere; its occurrence choice is free.
            return any(recurse(1, position, 0) for position in positions)
        target = previous + (query_positions[term_index] - query_positions[term_index - 1])
        for position in positions[bisect.bisect_left(positions, target - slop) :]:
            if position > target + slop:
                break  # sorted: every later position deviates further
            if cost + abs(position - target) > slop:
                continue  # this occurrence cannot fit; a nearer one might
            if recurse(term_index + 1, position, cost + abs(position - target)):
                return True
        return False

    return recurse(0, 0, 0)


def _intersect_cursors(cursors: list[OwnedPostingsCursor]) -> list[uuid.UUID]:
    """Multi-way AND over cursors: lagging heads jump via ``skip_to``.

    A document in the intersection must head every cursor. While heads
    disagree, every cursor lagging behind the maximum head is repositioned
    with ``skip_to(max_head)`` - documents strictly below it cannot be in
    the intersection because the lagging cursor's list is sorted and has
    nothing between its head and the target.
    """
    result: list[uuid.UUID] = []
    while True:
        heads: list[Posting] = []
        for cursor in cursors:
            posting = cursor.peek()
            if posting is None:
                return result
            heads.append(posting)
        docs = [head.doc for head in heads]
        low, high = min(docs), max(docs)
        if low == high:
            result.append(low)
            for cursor in cursors:
                cursor.advance()
            continue
        for cursor, head in zip(cursors, heads, strict=True):
            if head.doc < high:
                cursor.skip_to(high)


class BooleanEvaluator:
    """Evaluates a query AST against an :class:`Index` view.

    The analyzer must be the bundle the index was built with - in practice
    ``query_analyzer()``, which *is* ``index_analyzer()`` (ADR 007).
    """

    def __init__(self, index: Index, analyzer: Analyzer) -> None:
        self._index = index
        self._analyzer = analyzer

    def evaluate(self, node: Query) -> tuple[uuid.UUID, ...]:
        """Matched documents in ascending UUID order (deterministic)."""
        return tuple(sorted(self._evaluate(node)))

    # -- recursion -------------------------------------------------------------------

    def _evaluate(self, node: Query) -> set[uuid.UUID]:
        if isinstance(node, TermQuery):
            return self._term_docs(node.field, node.text)
        if isinstance(node, PhraseQuery):
            return self.phrase_docs(node)
        if isinstance(node, AndQuery):
            return self._and_docs(node.operands)
        if isinstance(node, OrQuery):
            union: set[uuid.UUID] = set()
            for operand in node.operands:
                union |= self._evaluate(operand)
            return union
        if isinstance(node, NotQuery):
            return set(self._index.document_ids()) - self._evaluate(node.operand)
        raise TypeError(f"unknown query node: {node!r}")  # pragma: no cover

    # -- leaves --------------------------------------------------------------------------

    def _term_cursor(self, field: str, term: str) -> OwnedPostingsCursor | None:
        cursors = self._index.posting_cursors(field, term)
        if not cursors:
            return None
        return OwnedPostingsCursor(cursors, self._index.winning_segment)

    def _analyze(self, text: str) -> list[str]:
        return [token.text for token in self._analyzer.analyze(text)]

    def _term_docs(self, field: str, text: str) -> set[uuid.UUID]:
        terms = self._analyze(text)
        if not terms:
            return set()  # stop-word-only query term: matches nothing
        return self._docs_for_terms(field, terms)

    def _docs_for_terms(self, field: str, terms: list[str]) -> set[uuid.UUID]:
        """Documents containing *every* listed analyzed term (AND semantics)."""
        result: set[uuid.UUID] | None = None
        for term in terms:
            cursor = self._term_cursor(field, term)
            docs = {posting.doc for posting in cursor.collect()} if cursor else set()
            result = docs if result is None else result & docs
        return result if result is not None else set()

    def phrase_docs(self, node: PhraseQuery) -> set[uuid.UUID]:
        """Documents matching a phrase node under the ADR 010 § 4 cost.

        Public because the ranking signals (ADR 011 § 2) reuse exact
        phrase matching for the phrase bonus without re-implementing it.
        """
        tokens = list(self._analyzer.analyze(node.text))
        if not tokens:
            return set()
        if len(tokens) == 1:
            return self._docs_for_terms(node.field, [tokens[0].text])
        cursors: list[OwnedPostingsCursor] = []
        for token in tokens:
            cursor = self._term_cursor(node.field, token.text)
            if cursor is None:
                return set()  # a phrase term missing from the index kills the phrase
            cursors.append(cursor)
        query_positions = [token.position for token in tokens]
        matched: set[uuid.UUID] = set()
        for doc in _intersect_cursors(cursors):
            position_lists = []
            for cursor in cursors:
                cursor.skip_to(doc)
                posting = cursor.peek()
                if posting is None or posting.doc != doc:  # pragma: no cover - candidate guarantee
                    raise RuntimeError(f"phrase candidate {doc} missing a term posting")
                position_lists.append(list(posting.positions))
            if phrase_matches(position_lists, query_positions, node.slop):
                matched.add(doc)
        return matched

    # -- operators ------------------------------------------------------------------------

    def _and_docs(self, operands: tuple[Query, ...]) -> set[uuid.UUID]:
        # Skip-pointer intersection applies when every operand is a term that
        # analyzes to exactly one token (the ADR 007 invariant for query
        # words). Anything else falls back to set intersection of the
        # recursively evaluated operands - same result, no postings lists.
        cursors: list[OwnedPostingsCursor] = []
        for operand in operands:
            if not isinstance(operand, TermQuery):
                return self._set_intersection(operands)
            terms = self._analyze(operand.text)
            if len(terms) != 1:
                return self._set_intersection(operands)
            cursor = self._term_cursor(operand.field, terms[0])
            if cursor is None:
                return set()
            cursors.append(cursor)
        return set(_intersect_cursors(cursors))

    def _set_intersection(self, operands: tuple[Query, ...]) -> set[uuid.UUID]:
        result: set[uuid.UUID] | None = None
        for operand in operands:
            docs = self._evaluate(operand)
            result = docs if result is None else result & docs
        return result if result is not None else set()
