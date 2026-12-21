"""Typed Pydantic request/response models for the v1 API (ADR 014).

These models *are* the OpenAPI contract: what the UI consumes is what
these declare. Response models carry no defaults that could drift from
the real values - everything is filled from real engine/index state.
"""

from __future__ import annotations

from datetime import date, datetime  # noqa: TC003 - Pydantic resolves annotations at runtime
from typing import Literal

from pydantic import BaseModel, Field

__all__ = [
    "AutocompleteItem",
    "AutocompleteResponse",
    "ClickRequest",
    "Correction",
    "ErrorResponse",
    "Expansion",
    "FieldStatsResponse",
    "HealthResponse",
    "HighlightRange",
    "IndexStatsResponse",
    "QueryAnatomy",
    "ResultItem",
    "ScoreComponentResponse",
    "SearchRequest",
    "SearchResponse",
    "SimilarResponse",
    "SnippetResponse",
    "StageTiming",
    "SuggestionResponse",
    "SurfaceTokenResponse",
]


class ErrorResponse(BaseModel):
    """The one error shape every non-2xx response uses (ADR 014)."""

    detail: str = Field(description="Human-readable explanation.")
    code: str = Field(description="Stable machine-readable code, e.g. 'not_found'.")


class HealthResponse(BaseModel):
    """Liveness probe: the API process is up and serving."""

    status: Literal["ok"] = "ok"


class FieldStatsResponse(BaseModel):
    """Per-field index aggregates (real values from the index)."""

    doc_count: int
    total_tokens: int
    avg_length: float


class IndexStatsResponse(BaseModel):
    """``GET /api/v1/index/stats``: real index numbers, nothing else."""

    num_docs: int = Field(description="Live documents in the index.")
    segment_count: int = Field(description="Segments listed in the manifest.")
    manifest_version: int = Field(description="Index version; changes on every commit.")
    fields: dict[str, FieldStatsResponse] = Field(description="Per-field aggregates.")


class ScoreComponentResponse(BaseModel):
    """One line of a result's score breakdown (the X-ray)."""

    name: str = Field(description="Line name, e.g. 'cat@body' or 'title_match'.")
    value: float
    detail: str = Field(description="Human-readable trace: frequencies, fractions, ages.")


class SurfaceTokenResponse(BaseModel):
    """One surviving query word: cleaned surface form + index stem."""

    word: str = Field(description="The word as analyzed (cleaned, lowercased).")
    stem: str = Field(description="The stem the index actually stores.")
    position: int = Field(description="Pre-filter position (stop words leave gaps).")


class Correction(BaseModel):
    """A spelling correction applied to the query (ADR 015)."""

    original: str
    corrected: str


class Expansion(BaseModel):
    """A synonym expansion applied to the query (ADR 015)."""

    term: str = Field(description="The source term the variants were expanded from.")
    variants: list[str] = Field(description="Added OR terms; the UI can remove them.")


class QueryAnatomy(BaseModel):
    """The 'query anatomy' object: what the engine did with the query.

    Always present, always honest: the original query is kept even when
    corrections or expansions changed what was actually searched, and
    every change is listed so the UI can show and undo it.
    """

    original: str = Field(description="Exactly what the user typed.")
    effective: str = Field(description="The query text that was actually searched.")
    adapted: bool = Field(
        description="True when natural-language adaptation rewrote the query (OR-join)."
    )
    tokens: list[SurfaceTokenResponse] = Field(description="Surviving query words + stems.")
    phrases: list[str] = Field(description="Quoted phrases detected in the effective query.")
    corrections: list[Correction] = Field(description="Spelling corrections applied (ADR 015).")
    expansions: list[Expansion] = Field(description="Synonym expansions applied (ADR 015).")
    embedding_model: str | None = Field(
        default=None, description="Embedding model used (semantic modes only)."
    )
    embedding_version: str | None = Field(
        default=None, description="Embedding version identifier (semantic modes only)."
    )


class SuggestionResponse(BaseModel):
    """``GET /api/v1/suggestions``: what a query *would* be corrected to.

    Same pipeline as search, without searching: the UI can offer
    "did you mean" before the user commits. Explicit-syntax queries
    never get suggestions (power users get exactly what they typed).
    """

    query: str
    suggestions: list[Correction]
    took_ms: float = Field(description="Measured server-side latency of this request.")


class AutocompleteItem(BaseModel):
    """One autocomplete completion.

    ``weight`` is the term's document frequency for ``source =
    "vocabulary"`` completions, and the number of past searches for
    ``source = "queries"`` completions - the two kinds merge into one
    ranked list, deterministically by ``(-weight, text)``.
    """

    text: str
    source: Literal["vocabulary", "queries"]
    weight: int


class AutocompleteResponse(BaseModel):
    """``GET /api/v1/autocomplete``: prefix completions, best first."""

    items: list[AutocompleteItem]
    took_ms: float = Field(description="Measured server-side latency of this request.")


class HighlightRange(BaseModel):
    """One highlighted character range inside ``SnippetResponse.text``."""

    start: int = Field(description="Inclusive character offset into the snippet text.")
    end: int = Field(description="Exclusive character offset into the snippet text.")


class SnippetResponse(BaseModel):
    """Best passage of a document with real highlight ranges (task A4).

    ``text`` is sliced from the analyzer-normalized body - the text the
    index actually saw, so it is lowercased and markup-stripped (the
    casing mapping is a parked improvement). ``highlights`` are exact
    character ranges into ``text`` (Phase 2 offset invariant:
    ``text[start:end]`` is the matched word), ready for the UI to wrap
    in ``<mark>`` - the API emits plain text, never markup.
    ``truncated_start``/``truncated_end`` report whether the passage
    was cut from a larger document; the UI renders the ellipses, so
    ``text`` itself carries no added punctuation.

    A result whose cleaned body is missing on disk gets ``snippet:
    null`` - honest, never a fabricated passage.
    """

    text: str
    highlights: list[HighlightRange]
    truncated_start: bool
    truncated_end: bool


class ResultItem(BaseModel):
    """One search result: score + enough metadata to render a card."""

    doc_id: str
    score: float
    title: str | None = None
    source: str = Field(description="canonical_source of the document.")
    published_at: datetime | None = None
    content_kind: str
    language: str | None = None
    snippet: SnippetResponse | None = Field(
        default=None, description="Highlighted best passage; null when the body is unavailable."
    )
    explanation: list[ScoreComponentResponse] | None = Field(
        default=None, description="Present only when explain=true (the X-ray)."
    )


class SearchRequest(BaseModel):
    """``POST /api/v1/search`` body (GET uses the same fields as params).

    The optional filters (ADR 016) are applied to the candidate set
    *before* ranking, so ``total`` is the true post-filter total and
    filtering can never distort the scores. All present filters
    combine with AND; a query filtered down to nothing is an honest
    empty page, never an error and never a fallback to unfiltered
    results.
    """

    query: str = Field(min_length=1, description="The user's query text.")
    method: Literal["boolean", "tfidf", "bm25", "bm25f", "semantic", "hybrid", "hybrid_rerank"] = (
        Field(
            default="bm25",
            description="Retrieval method (Phase 4 lexical + Phase 7 semantic surface).",
        )
    )
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=10, ge=1)
    explain: bool = Field(default=False, description="Attach the score breakdown.")
    domain: str | None = Field(
        default=None,
        description="Domain filter: host of the source (scheme for scheme-only "
        "sources, e.g. 'scifact'). Exact match, case-insensitive.",
    )
    date_from: date | None = Field(
        default=None,
        description="Inclusive earliest published day (UTC); undated documents "
        "never match a date filter.",
    )
    date_to: date | None = Field(
        default=None,
        description="Inclusive latest published day (UTC); undated documents "
        "never match a date filter.",
    )
    content_kind: str | None = Field(
        default=None, description="Content type filter, e.g. 'text/html'."
    )
    language: str | None = Field(default=None, description="Language filter, e.g. 'en'.")


class StageTiming(BaseModel):
    """One measured pipeline stage (Phase 7 staged loading states)."""

    name: str = Field(description="Stage name: lexical, semantic, fusion or rerank.")
    ms: float = Field(description="Measured wall-clock milliseconds for this stage.")


class SearchResponse(BaseModel):
    """``GET``/``POST /api/v1/search``: ranked results + full anatomy."""

    query: QueryAnatomy
    method: str
    total: int = Field(description="True total of matching documents (after filters).")
    page: int
    page_size: int
    took_ms: float = Field(description="Measured server-side latency of this request.")
    results: list[ResultItem]
    stages: list[StageTiming] = Field(
        default_factory=list,
        description="Measured per-stage timings (semantic modes; empty for lexical).",
    )
    request_id: str = Field(
        default="",
        description="Random per-request ID; joins click events to this search (ADR 025).",
    )


class ClickRequest(BaseModel):
    """``POST /api/v1/search/click`` body (opt-in click tracking)."""

    request_id: str = Field(min_length=1, description="The search response's request_id.")
    doc_id: str = Field(min_length=1, description="Clicked result's document UUID.")
    rank: int = Field(ge=1, description="1-based rank of the clicked result.")
    synthetic: bool = False


class DocumentResponse(BaseModel):
    """``GET /api/v1/documents/{id}``: metadata + cleaned content.

    ``body`` is null when the cleaned-content file is missing or corrupt
    while the metadata row exists - the same honest-null rule the
    snippet uses (A4): the card renders from real metadata, and the
    missing content is reported, never fabricated.
    """

    id: str
    canonical_source: str
    title: str | None = None
    description: str | None = None
    body: str | None = Field(
        default=None, description="Cleaned main text; null when unavailable on disk."
    )
    headings: list[str]
    language: str | None = None
    published_at: datetime | None = None
    author: str | None = None
    source_system: str
    content_kind: str
    content_hash: str
    extraction_status: str
    created_at: datetime
    updated_at: datetime


class SimilarResponse(BaseModel):
    """``GET /api/v1/documents/{id}/similar``: lexical look-alikes (A5).

    Similarity is *lexical only* in Phase 6: the document's own most
    frequent index terms (from its analyzed token stream) become a
    BM25 query, and the source document is excluded from the results.
    ``lexical`` is a constant ``true`` so the UI can never imply
    semantic similarity - embeddings arrive in Phase 7 and will get
    their own, separately labeled endpoint.
    """

    lexical: Literal[True] = Field(
        description="Constant true: similarity is lexical (BM25 over the document's terms)."
    )
    terms: list[str] = Field(
        description="The document's top index terms, ranked by in-document frequency."
    )
    query: str = Field(description="The BM25 query built from ``terms`` (OR-joined).")
    took_ms: float = Field(description="Measured server-side latency of this request.")
    results: list[ResultItem]
