# ADR 016: Filters before ranking, pagination, response cache

- Status: accepted (2026-12-19, Phase 6)

## Context

The API needs metadata filters (domain, date range, document type,
language) "applied consistently with ranking", paginated results with
a true total, and an in-process cache for frequent queries that
invalidates when the index changes. The Phase 4 `search()` scores
whatever its boolean evaluation returns; it knows nothing about
document metadata (by design - "the retrieval core never imports the
ingestion store").

## Decision

- **Filter before rank, exactly.** Additive engine surface only -
  existing `search()` behavior is untouched (pinned by tests comparing
  old vs new call paths):
  - `matched_documents(index, query, *, analyzer)` -> the full
    candidate tuple (parse + boolean evaluation, same code path as
    `search()`);
  - `search(..., candidates: Sequence[uuid.UUID] | None = None)`:
    when given, the Boolean evaluation step is skipped and scoring runs
    over exactly these documents (the caller - the API service -
    already computed candidates via `matched_documents` and applied
    filters, so re-intersecting would be wasteful). Scores, signals and
    top-K are computed over exactly the visible set: filters cannot
    distort ranking. `None` keeps Phase 4 behavior byte-for-byte.
    (Correction note: this ADR first sketched an `allowed=`
    intersection parameter; the `candidates=` override is the simpler
    equivalent given the service owns the candidate step.)
  The API service: adapt query (ADR 013 rules) -> `matched_documents`
  -> filter candidates by document metadata -> `search(allowed=...)`
  -> true total = len(filtered set). Pagination slices the ranked
  list; `page * page_size` beyond the total returns an empty page,
  never an error.
- **Filters derive from the existing document model** (no schema
  change): domain = host of `canonical_source` (scheme-only sources
  like `scifact://` use the scheme), date range on `published_at`
  (documents without a date never match a date filter), type =
  `content_kind`, language = `language`.
- **Cache**: in-process, bounded (LRU, default 256 entries), key =
  the full request (adapted query, method, page, page_size, filters,
  explain) **plus the index version**; entries are dropped whenever
  the index version changes (checked per request against the manifest
  version/commit hash). No TTL - index-version invalidation is the
  only correctness rule; staleness within one version is impossible
  because search is deterministic. Multi-process consistency is out
  of scope (single-process v0.1; Redis-scale caching is Phase 8+).
  (Amendment, same day: the first implementation cached the whole
  rendered response, which went stale when a cleaned body file was
  deleted without a re-index - snippets are read from the content
  store, which can change independently of the index version, and the
  A4 honesty rule (missing/corrupt body -> null snippet, never a
  fabricated passage) must hold on cache hits too. The cache now
  stores the engine's ranking snapshot - post-filter `total`, the page
  of engine `SearchResult`s, highlight stems, and the query anatomy,
  all deterministic within one version; cards and snippets are
  rebuilt from the live store on every hit, and a hit's `took_ms`
  measures that rebuild, never the original miss's latency re-served
  as fresh work.)

## Consequences

- `Index` gains a cheap public version accessor (manifest
  version/commit hash) for cache keys and vocabulary-structure
  invalidation (ADR 015).
- Scoring cost for filtered queries is over the filtered set only -
  never more than unfiltered search.
- A query whose candidates are all filtered out returns an honest
  empty page with `total: 0`, never a fallback to unfiltered results.