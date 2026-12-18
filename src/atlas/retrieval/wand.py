"""WAND dynamic pruning for conjunctive BM25 top-K (Phase 4 stretch).

Classic WAND (Broder et al. 2003) over the *unweighted* per-(field, term)
BM25 components of :mod:`atlas.ranking.bm25`:

- every term carries an upper bound ``U_t`` on the component any document
  can contribute: BM25's ``S`` is increasing in ``tf`` and decreasing in
  ``dl``, so ``U_t = idf * S(tf_max, B_min)`` over the term's own
  postings (``tf_max`` = largest term frequency, ``B_min`` = smallest
  length norm among documents carrying the term);
- cursors (chunk 2's owned, skip-aware merge) walk documents in UUID
  order; at each step the terms are visited in head-document order,
  accumulating upper bounds until the sum reaches the current threshold
  ``T`` (the k-th best score so far, 0 until k documents are scored).
  The crossing document is the *pivot*: every document before it has a
  score bounded by a prefix sum strictly below ``T`` and can never enter
  the top-K, so all lagging cursors ``skip_to`` the pivot;
- when every term sits on the pivot, the document is scored exhaustively
  (the exact :func:`atlas.ranking.bm25.bm25_component` values, summed
  with ``math.fsum`` in pair order - bit-identical to
  :meth:`BM25Ranker.score_all`).

The pruning is *exact*, not approximate: a document is dropped only when
the sum of upper bounds over the terms that can contain it is strictly
below ``T``, and ``T`` is the k-th best *score*, so ties at ``T`` (which
the (score desc, doc UUID asc) order can decide) are never pruned. The
test suite proves WAND's top-K equals exhaustive scoring's top-K on
seeded random corpora.

Scope (v1 stretch): conjunctive queries over explicit (field, term)
pairs, unweighted BM25, no signals. Signals add per-document terms
whose bounds would need their own analysis; wiring WAND under
:func:`atlas.retrieval.engine.search` for the conjunctive core is
parked (``docs/parking-lot.md``).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from atlas.ranking.bm25 import BM25Config, bm25_component
from atlas.retrieval.cursors import OwnedPostingsCursor

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from atlas.indexing.index import Index

__all__ = ["wand_top_k"]


def wand_top_k(
    index: Index,
    pairs: Sequence[tuple[str, str]],
    k: int,
    config: BM25Config | None = None,
) -> list[tuple[uuid.UUID, float]]:
    """Top-K of a conjunctive BM25 query, pruned by WAND (see docstring).

    ``pairs`` are ``(field, term)`` pairs, deduplicated in order; the
    result is ``[(doc, score), ...]`` under (score desc, doc UUID asc),
    identical to exhaustive :class:`BM25Ranker` scoring's top-K. Empty
    when any pair matches nothing or ``k <= 0`` raises ``ValueError``.
    """
    if k <= 0:
        raise ValueError(f"k must be positive, got {k}")
    resolved = BM25Config() if config is None else config
    unique: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for pair in pairs:
        if pair not in seen:
            seen.add(pair)
            unique.append(pair)
    if not unique:
        return []

    n_docs = index.num_docs
    cursors: list[OwnedPostingsCursor] = []
    bounds: list[float] = []
    dfs: list[int] = []
    avgdls: list[float] = []
    for field, term in unique:
        postings = index.postings(field, term)
        if not postings:
            return []
        df = len(postings)
        tf_max = max(posting.tf for posting in postings)
        dl_min = min(
            length
            for length in (index.length(posting.doc, field) for posting in postings)
            if length is not None
        )
        avgdl = index.field_stats(field).avg_length
        b_min = 1.0 - resolved.b + resolved.b * (dl_min / avgdl)
        idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
        bounds.append(idf * tf_max * (resolved.k1 + 1.0) / (tf_max + resolved.k1 * b_min))
        dfs.append(df)
        avgdls.append(avgdl)
        cursors.append(
            OwnedPostingsCursor(index.posting_cursors(field, term), index.winning_segment)
        )

    heads = [cursor.peek() for cursor in cursors]
    scored: dict[uuid.UUID, float] = {}
    while True:
        # (head document, pair index), sorted; a None head means that pair
        # is exhausted, which ends the conjunctive walk.
        active = [(head.doc, i) for i, head in enumerate(heads) if head is not None]
        if len(active) < len(cursors):
            break
        active.sort()
        threshold = _kth_best(scored, k)
        pivot: uuid.UUID | None = None
        total = 0.0
        for doc, i in active:
            total += bounds[i]
            if total >= threshold:
                pivot = doc
                break
        if pivot is None:
            # Every remaining document scores below the k-th best: done.
            break
        for i, head in enumerate(heads):
            if head is not None and head.doc < pivot:
                cursors[i].skip_to(pivot)
                heads[i] = cursors[i].peek()
        at_pivot = [i for i, head in enumerate(heads) if head is not None and head.doc == pivot]
        if len(at_pivot) == len(cursors):
            components: list[float] = []
            for i in at_pivot:
                head = heads[i]
                length = index.length(pivot, unique[i][0])
                # at_pivot only names live heads, and a live posting implies
                # the field length exists (bm25_component guards the same).
                assert head is not None and length is not None
                components.append(
                    bm25_component(
                        head.tf,
                        dfs[i],
                        length,
                        avgdls[i],
                        n_docs,
                        resolved.k1,
                        resolved.b,
                    )
                )
            scored[pivot] = math.fsum(components)
        # Whether complete or not, every cursor sitting on the pivot moves
        # past it: a complete pivot is scored and done, and an incomplete
        # pivot can never host a conjunctive candidate (some term lacks the
        # document). Without this step a term whose upper bound alone reaches
        # the threshold would re-select the same pivot forever.
        for i in at_pivot:
            cursors[i].advance()
            heads[i] = cursors[i].peek()

    ranked = sorted(scored.items(), key=lambda item: (-item[1], item[0]))
    return ranked[:k]


def _kth_best(scored: dict[uuid.UUID, float], k: int) -> float:
    """The k-th best score so far, or 0.0 while fewer than k are scored."""
    if len(scored) < k:
        return 0.0
    return sorted(scored.values(), reverse=True)[k - 1]
