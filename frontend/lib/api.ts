/**
 * Typed client for the ATLAS `/api/v1` surface (ADR 014).
 *
 * The interfaces below mirror `src/atlas/api/schemas.py` 1:1 - that
 * module IS the contract. If a field changes there, this file must
 * change here; the Playwright suite (B5) exercises the real responses
 * so drift fails loudly, not silently.
 *
 * The UI never invents data: every value rendered comes from one of
 * these functions, and every failure surfaces as an honest error
 * state built from the API's `{detail, code}` body.
 */

// 127.0.0.1, not localhost: on machines where something else listens on
// [::1]:8000 (e.g. a Docker/WSL port relay), "localhost" resolves to
// IPv6 first and the browser talks to the wrong server. uvicorn binds
// IPv4, so the explicit address is the honest one.
export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000";

export type SearchMethod =
  | "boolean"
  | "tfidf"
  | "bm25"
  | "bm25f"
  | "semantic"
  | "hybrid"
  | "hybrid_rerank";

/** Lexical methods are Phase 4; the rest are Phase 7 (semantic surface). */
export const LEXICAL_METHODS: SearchMethod[] = ["bm25", "bm25f", "tfidf", "boolean"];
export const SEMANTIC_METHODS: SearchMethod[] = ["semantic", "hybrid", "hybrid_rerank"];

/** The one error shape every non-2xx response uses (ADR 014). */
export interface ErrorResponse {
  detail: string;
  code: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export interface FieldStats {
  doc_count: number;
  total_tokens: number;
  avg_length: number;
}

export interface IndexStats {
  num_docs: number;
  segment_count: number;
  manifest_version: number;
  fields: Record<string, FieldStats>;
}

export interface ScoreComponent {
  name: string;
  value: number;
  detail: string;
}

export interface SurfaceToken {
  word: string;
  stem: string;
  position: number;
}

export interface Correction {
  original: string;
  corrected: string;
}

export interface Expansion {
  term: string;
  variants: string[];
}

/** What the engine actually did with the query (always present). */
export interface QueryAnatomy {
  original: string;
  effective: string;
  adapted: boolean;
  tokens: SurfaceToken[];
  phrases: string[];
  corrections: Correction[];
  expansions: Expansion[];
  /** Present only for semantic modes (ADR 019). */
  embedding_model?: string | null;
  embedding_version?: string | null;
}

/** One measured pipeline stage (semantic modes only). */
export interface StageTiming {
  name: string; // lexical | semantic | fusion | rerank
  ms: number;
}

export interface HighlightRange {
  start: number;
  end: number;
}

/**
 * Best passage + exact character ranges into `text`. The API emits
 * plain text, never markup; the UI wraps ranges in <mark>.
 * `text` is null-free but a missing/corrupt body yields snippet: null.
 */
export interface Snippet {
  text: string;
  highlights: HighlightRange[];
  truncated_start: boolean;
  truncated_end: boolean;
}

export interface ResultItem {
  doc_id: string;
  score: number;
  title: string | null;
  source: string;
  published_at: string | null;
  content_kind: string;
  language: string | null;
  snippet: Snippet | null;
  /** Present only when explain=true (the X-ray). */
  explanation: ScoreComponent[] | null;
}

export interface SearchResponse {
  query: QueryAnatomy;
  method: string;
  total: number;
  page: number;
  page_size: number;
  took_ms: number;
  results: ResultItem[];
  /** Measured per-stage timings; empty for lexical methods. */
  stages: StageTiming[];
}

export interface SearchParams {
  query: string;
  method?: SearchMethod;
  page?: number;
  page_size?: number;
  explain?: boolean;
  domain?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  content_kind?: string | null;
  language?: string | null;
}

export interface SuggestionResponse {
  query: string;
  suggestions: Correction[];
  took_ms: number;
}

export interface AutocompleteItem {
  text: string;
  source: "vocabulary" | "queries";
  weight: number;
}

export interface AutocompleteResponse {
  items: AutocompleteItem[];
  took_ms: number;
}

export interface DocumentResponse {
  id: string;
  canonical_source: string;
  title: string | null;
  description: string | null;
  /** null when the cleaned-content file is missing/corrupt - honest. */
  body: string | null;
  headings: string[];
  language: string | null;
  published_at: string | null;
  author: string | null;
  source_system: string;
  content_kind: string;
  content_hash: string;
  extraction_status: string;
  created_at: string;
  updated_at: string;
}

/** Lexical similarity only in Phase 6 - `lexical` is constant true. */
export interface SimilarResponse {
  lexical: true;
  terms: string[];
  query: string;
  took_ms: number;
  results: ResultItem[];
}

/**
 * Builds the `/api/v1/search` query string. Only non-default values
 * are sent, so result permalinks stay short and copyable.
 */
export function searchQueryString(params: SearchParams): string {
  const sp = new URLSearchParams();
  sp.set("query", params.query);
  if (params.method && params.method !== "bm25") {
    sp.set("method", params.method);
  }
  if (params.page && params.page > 1) sp.set("page", String(params.page));
  if (params.page_size && params.page_size !== 10) {
    sp.set("page_size", String(params.page_size));
  }
  if (params.explain) sp.set("explain", "true");
  if (params.domain) sp.set("domain", params.domain);
  if (params.date_from) sp.set("date_from", params.date_from);
  if (params.date_to) sp.set("date_to", params.date_to);
  if (params.content_kind) sp.set("content_kind", params.content_kind);
  if (params.language) sp.set("language", params.language);
  return sp.toString();
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { signal });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "Could not reach the ATLAS backend.");
  }
  if (!response.ok) {
    // The one error shape (ADR 014); anything else degrades to a
    // generic code so the UI can still render an honest error.
    let code = "internal_error";
    let detail = `Request failed with status ${response.status}.`;
    try {
      const body = (await response.json()) as Partial<ErrorResponse>;
      if (typeof body.code === "string") code = body.code;
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // Non-JSON error body (proxy, crash): keep the generic shape.
    }
    throw new ApiError(response.status, code, detail);
  }
  return (await response.json()) as T;
}

export function getSearch(
  params: SearchParams,
  signal?: AbortSignal,
): Promise<SearchResponse> {
  return getJson(`/api/v1/search?${searchQueryString(params)}`, signal);
}

export function getIndexStats(signal?: AbortSignal): Promise<IndexStats> {
  return getJson("/api/v1/index/stats", signal);
}

export function getAutocomplete(
  prefix: string,
  limit = 10,
  signal?: AbortSignal,
): Promise<AutocompleteResponse> {
  const sp = new URLSearchParams({ prefix, limit: String(limit) });
  return getJson(`/api/v1/autocomplete?${sp.toString()}`, signal);
}

export function getSuggestions(
  query: string,
  signal?: AbortSignal,
): Promise<SuggestionResponse> {
  const sp = new URLSearchParams({ query });
  return getJson(`/api/v1/suggestions?${sp.toString()}`, signal);
}

export function getDocument(
  id: string,
  signal?: AbortSignal,
): Promise<DocumentResponse> {
  return getJson(`/api/v1/documents/${encodeURIComponent(id)}`, signal);
}

export function getSimilar(
  id: string,
  limit = 10,
  signal?: AbortSignal,
): Promise<SimilarResponse> {
  const sp = new URLSearchParams({ limit: String(limit) });
  return getJson(
    `/api/v1/documents/${encodeURIComponent(id)}/similar?${sp.toString()}`,
    signal,
  );
}

/**
 * Builds a frontend `/search?...` href (the page's `q` param, not the
 * API's `query`). Non-default values only, so permalinks stay short
 * and copyable (PLAN 2.5). Used by the mode selector, filters,
 * anatomy-strip undo/remove actions and pagination - every state
 * change of the results page is a link, so back/forward and sharing
 * just work.
 */
export function searchPageHref(params: SearchParams): string {
  const { query, ...rest } = params;
  const sp = new URLSearchParams(searchQueryString({ query, ...rest }));
  sp.delete("query");
  // Rebuild in page-param order: q first, then the rest.
  const page = new URLSearchParams();
  page.set("q", query);
  for (const [key, value] of sp.entries()) page.set(key, value);
  return `/search?${page.toString()}`;
}