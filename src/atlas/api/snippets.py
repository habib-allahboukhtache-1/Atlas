"""Snippet generation and highlighting (Phase 6, task A4).

The Phase 2 offset invariant makes this possible: every analyzed token
carries ``start``/``end`` character offsets into the *normalized* text -
the text the analyzer's ``text_steps`` produced, before tokenizing
(``tokens.py``: "``normalized[start:end]`` is the surviving word, used
for snippets and highlighting in later phases"). So a snippet is:

1. re-run the analyzer's text steps over the cleaned body to recover
   that normalized text (deterministic: the same steps, same input);
2. re-analyze the body with the very same analyzer bundle - the token
   offsets then point into step 1's text by construction;
3. pick the densest window of query-term hits that fits the character
   budget, grow it with surrounding context, and slice on token
   boundaries - never mid-word;
4. report highlight ranges relative to the slice, plus honest
   ``truncated_start``/``truncated_end`` flags. The UI renders the
   ellipses, so ``text`` carries no added punctuation.

Two deliberate v0.1 limits (both in ``docs/parking-lot.md``):

- **Casing**: the slice comes from the normalized text, so it is
  lowercased and markup-stripped. Mapping highlights back onto the
  original casing needs an offset map through the lowercase step.
- **Phrase highlighting is per word**: every stem of a phrase query is
  highlighted where it occurs; merging adjacent words into one
  ``<mark>`` run is a display refinement.

The text is plain (already HTML-stripped by the analyzer's clean step,
and JSON transport is inherently safe); the response contract is
``text + ranges``, the UI escapes and wraps. Nothing here emits markup.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.query.ast import AndQuery, NotQuery, OrQuery, PhraseQuery, Query, TermQuery

if TYPE_CHECKING:
    from collections.abc import Sequence

    from atlas.analysis.analyzer import Analyzer
    from atlas.analysis.tokens import Token

__all__ = [
    "DEFAULT_SNIPPET_MAX_CHARS",
    "Highlight",
    "Snippet",
    "build_snippet",
    "normalized_text",
    "query_stems",
]

# Fallback budget when the caller does not configure one (ApiSettings
# carries the configured value; ~280 chars is roughly two sentences).
DEFAULT_SNIPPET_MAX_CHARS = 280


@dataclass(frozen=True, slots=True)
class Highlight:
    """One highlighted character range, relative to ``Snippet.text``."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Snippet:
    """A best-passage slice with highlight ranges and honest flags."""

    text: str
    highlights: tuple[Highlight, ...]
    truncated_start: bool
    truncated_end: bool


def normalized_text(analyzer: Analyzer, body: str) -> str:
    """The text the analyzer's tokenizer saw for ``body`` (Phase 2 space).

    Replays exactly the ``text_steps`` chain :meth:`Analyzer.analyze`
    runs internally, so token offsets recovered from the same analyzer
    point into this string.
    """
    current = body
    for step in analyzer.text_steps:
        current = step.apply(current)
    return current


def query_stems(node: Query, analyzer: Analyzer) -> frozenset[str]:
    """Index terms the query searches for, resolved exactly like the engine.

    Each :class:`TermQuery` / :class:`PhraseQuery` text goes through the
    same ``analyzer.analyze`` call the Boolean evaluator makes
    (``retrieval/boolean.py``), so the stems here are the stems the
    index actually matched - never a re-stem of an already-stemmed
    adaptation term. NOT operands are collected too: a document that
    matched a NOT clause cannot contain the excluded term as an index
    term, so collecting is a safe no-op there, and it keeps the walk
    polarity-free (simpler, and slop-phrase negations still highlight
    their words honestly).
    """
    stems: set[str] = set()
    _collect_stems(node, analyzer, stems)
    return frozenset(stems)


def build_snippet(
    body: str,
    stems: frozenset[str],
    analyzer: Analyzer,
    *,
    max_chars: int = DEFAULT_SNIPPET_MAX_CHARS,
) -> Snippet:
    """Best passage of ``body`` for the query terms ``stems``.

    Deterministic and pure: same inputs, byte-identical output. When no
    token matches (possible only for queries whose match came from
    structure the words do not appear in, e.g. a NOT-only query), the
    leading window is returned unhighlighted - an honest start-of-
    document view, never a fabricated match.
    """
    normalized = normalized_text(analyzer, body)
    tokens = list(analyzer.analyze(body))
    if not tokens:
        # No analyzable text at all: show the honest leading characters,
        # cut on a whitespace boundary when possible.
        return _leading_chars(normalized, max_chars)

    hits = [index for index, token in enumerate(tokens) if token.text in stems]
    # ``first``/``last`` are inclusive token indices (see _choose_window).
    first, last = _choose_window(tokens, hits, max_chars)
    base = tokens[first].start
    return Snippet(
        text=normalized[tokens[first].start : tokens[last].end],
        highlights=tuple(
            Highlight(start=token.start - base, end=token.end - base)
            for token in tokens[first : last + 1]
            if token.text in stems
        ),
        truncated_start=first > 0,
        truncated_end=last < len(tokens) - 1,
    )


# --- internals ---------------------------------------------------------------------


def _collect_stems(node: Query, analyzer: Analyzer, stems: set[str]) -> None:
    """Walk the AST, resolving every leaf's text through the analyzer."""
    if isinstance(node, TermQuery | PhraseQuery):
        stems.update(token.text for token in analyzer.analyze(node.text))
    elif isinstance(node, NotQuery):
        _collect_stems(node.operand, analyzer, stems)
    elif isinstance(node, AndQuery | OrQuery):
        for operand in node.operands:
            _collect_stems(operand, analyzer, stems)


def _span(tokens: Sequence[Token], first: int, last: int) -> int:
    """Character span of tokens ``first``..``last`` inclusive."""
    return tokens[last].end - tokens[first].start


def _choose_window(tokens: Sequence[Token], hits: Sequence[int], max_chars: int) -> tuple[int, int]:
    """The densest hit window within budget, grown with context.

    Every candidate window starts at a hit and runs to the furthest hit
    the budget allows; the winner has the most hits (ties: earliest
    start), then surrounding tokens are folded in while they fit. A
    single word longer than the budget still forms its own window -
    word boundaries beat the budget, never the reverse.
    """
    count = len(tokens)
    if not hits:
        last = 0
        while last + 1 < count and _span(tokens, 0, last + 1) <= max_chars:
            last += 1
        return 0, last

    best_first = hits[0]
    best_last = hits[0]
    best_run = 0
    for start_index in range(len(hits)):
        end_index = start_index
        while (
            end_index + 1 < len(hits)
            and _span(tokens, hits[start_index], hits[end_index + 1]) <= max_chars
        ):
            end_index += 1
        run = end_index - start_index + 1
        if run > best_run or (run == best_run and hits[start_index] < best_first):
            best_run = run
            best_first = hits[start_index]
            best_last = hits[end_index]

    first, last = best_first, best_last
    while first > 0 and _span(tokens, first - 1, last) <= max_chars:
        first -= 1
    while last + 1 < count and _span(tokens, first, last + 1) <= max_chars:
        last += 1
    return first, last


def _leading_chars(normalized: str, max_chars: int) -> Snippet:
    """Fallback window for bodies with no analyzable tokens."""
    if len(normalized) <= max_chars:
        return Snippet(text=normalized, highlights=(), truncated_start=False, truncated_end=False)
    head = normalized[:max_chars]
    if not head[-1].isspace():
        # Cut back to the last whitespace so the snippet ends on a word
        # boundary; a single word longer than the budget is hard-cut
        # (there is no boundary to honour).
        cut = len(head)
        while cut > 0 and not head[cut - 1].isspace():
            cut -= 1
        head = head[:cut] if cut > 0 else normalized[:max_chars]
    return Snippet(
        text=head.rstrip(),
        highlights=(),
        truncated_start=False,
        truncated_end=True,
    )
