"""Turning engine results into typed API cards (tasks A4, A5).

Both the search service and the document service render results the
same way, so the shaping lives here once:

- :func:`result_item` shapes one engine :class:`SearchResult` into a
  :class:`ResultItem` - metadata from the store, score from the engine
  (never recomputed), optional X-ray, optional snippet. A result whose
  metadata row is missing is honestly dropped (returns ``None``): the
  index is built from the store, so a missing row means the two
  disagree, and the card cannot be rendered truthfully.
- :func:`snippet_response_for` builds the A4 snippet for one document;
  ``None`` when the cleaned body file is missing or corrupt - the card
  still renders from metadata, and the missing content is reported,
  never fabricated.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from atlas.api.schemas import (
    HighlightRange,
    ResultItem,
    ScoreComponentResponse,
    SnippetResponse,
)
from atlas.api.snippets import build_snippet

if TYPE_CHECKING:
    import uuid

    from atlas.analysis.analyzer import Analyzer
    from atlas.api.services import Services
    from atlas.api.snippets import Snippet
    from atlas.retrieval.engine import SearchResult

__all__ = ["chunk_snippet_response_for", "result_item", "snippet_response_for"]


def result_item(
    services: Services,
    result: SearchResult,
    stems: frozenset[str],
    analyzer: Analyzer,
) -> ResultItem | None:
    """Shape one engine result; None when the store has no metadata row."""
    doc = services.store.get(result.doc)
    if doc is None:
        return None
    explanation = None
    if result.explanation is not None:
        explanation = [
            ScoreComponentResponse(
                name=component.name, value=component.value, detail=component.detail
            )
            for component in result.explanation.components
        ]
    return ResultItem(
        doc_id=str(result.doc),
        score=result.score,
        title=doc.title,
        source=doc.canonical_source,
        published_at=doc.published_at,
        content_kind=doc.content_kind.value,
        language=doc.language,
        snippet=(
            chunk_snippet_response_for(services, result, stems, analyzer)
            if result.best_chunk is not None
            else snippet_response_for(services, result.doc, stems, analyzer)
        ),
        explanation=explanation,
    )


def snippet_response_for(
    services: Services,
    doc_id: uuid.UUID,
    stems: frozenset[str],
    analyzer: Analyzer,
) -> SnippetResponse | None:
    """Build one result snippet; None when the cleaned body is unavailable.

    The index row exists but the content file does not (or is corrupt):
    the card still renders from metadata, and the snippet is honestly
    null - never a fabricated passage, never a 500.
    """
    try:
        body, _headings = services.content.load_cleaned(doc_id)
    except (OSError, ValueError):
        return None
    snippet = build_snippet(
        body,
        stems,
        analyzer,
        max_chars=services.settings.api.snippet_max_chars,
    )
    return _to_response(snippet)


def chunk_snippet_response_for(
    services: Services,
    result: SearchResult,
    stems: frozenset[str],
    analyzer: Analyzer,
) -> SnippetResponse | None:
    """Snippet from the semantic best chunk (Phase 7).

    The chunk is the exact body slice `[start:end]`; snippet
    windowing + lexical highlighting then run inside that slice,
    so a semantic-only match with no lexical terms honestly shows
    the chunk's opening passage with no marks. A missing/corrupt
    body file yields None, same as the lexical path.
    """
    hit = result.best_chunk
    assert hit is not None
    try:
        body, _headings = services.content.load_cleaned(result.doc)
    except (OSError, ValueError):
        return None
    chunk_text = body[hit.start : hit.end]
    snippet = build_snippet(
        chunk_text,
        stems,
        analyzer,
        max_chars=services.settings.api.snippet_max_chars,
    )
    return _to_response(snippet)


def _to_response(snippet: Snippet) -> SnippetResponse:
    return SnippetResponse(
        text=snippet.text,
        highlights=[
            HighlightRange(start=highlight.start, end=highlight.end)
            for highlight in snippet.highlights
        ],
        truncated_start=snippet.truncated_start,
        truncated_end=snippet.truncated_end,
    )
