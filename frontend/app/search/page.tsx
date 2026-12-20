import Link from "next/link";
import type { Metadata } from "next";
import { FilterPanel } from "@/components/FilterPanel";
import { ModeSelector } from "@/components/ModeSelector";
import { Pagination } from "@/components/Pagination";
import { QueryAnatomyStrip } from "@/components/QueryAnatomyStrip";
import { ResultCard } from "@/components/ResultCard";
import { SearchField } from "@/components/SearchField";
import { StageStrip } from "@/components/StageStrip";
import {
  ApiError,
  getSearch,
  searchPageHref,
  type SearchMethod,
  type SearchParams,
  type SearchResponse,
} from "@/lib/api";

/**
 * Search results (PLAN 2.4 B): a server component reading the
 * permalink params (q, method, page, filters), fetching the real
 * /api/v1/search response, and rendering cards, the anatomy strip,
 * the mode selector, filters and pagination around it.
 *
 * `explain=true` is always requested so the X-ray breakdown is
 * present in the payload - expanding a card is then instant, never
 * a spinner. Every number on the page (total, page, took_ms,
 * scores) comes from that one real response.
 */

export const metadata: Metadata = {
  title: "Search - ATLAS",
};

const METHOD_VALUES: SearchMethod[] = [
  "bm25",
  "bm25f",
  "tfidf",
  "boolean",
  "semantic",
  "hybrid",
  "hybrid_rerank",
];

function firstParam(
  value: string | string[] | undefined,
): string | undefined {
  if (Array.isArray(value)) return value[0];
  return value;
}

function parsePositiveInt(value: string | undefined, fallback: number): number {
  const parsed = Number.parseInt(value ?? "", 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

function parseMethod(value: string | undefined): SearchMethod {
  return METHOD_VALUES.some((method) => method === value)
    ? (value as SearchMethod)
    : "bm25";
}

export default async function SearchPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const query = firstParam(params.q) ?? "";
  const method = parseMethod(firstParam(params.method));
  const page = parsePositiveInt(firstParam(params.page), 1);
  const pageSize = parsePositiveInt(firstParam(params.page_size), 10);

  const searchParamsForApi: SearchParams = {
    query,
    method,
    page,
    page_size: pageSize,
    explain: true,
    domain: firstParam(params.domain) || null,
    date_from: firstParam(params.date_from) || null,
    date_to: firstParam(params.date_to) || null,
    content_kind: firstParam(params.content_kind) || null,
    language: firstParam(params.language) || null,
  };

  let result: SearchResponse | null = null;
  let error: ApiError | null = null;
  if (query.trim() !== "") {
    try {
      result = await getSearch(searchParamsForApi);
    } catch (caught) {
      error =
        caught instanceof ApiError
          ? caught
          : new ApiError(0, "network_error", "Could not reach the ATLAS backend.");
    }
  }

  const baseParams: SearchParams = {
    query,
    method,
    domain: searchParamsForApi.domain,
    date_from: searchParamsForApi.date_from,
    date_to: searchParamsForApi.date_to,
    content_kind: searchParamsForApi.content_kind,
    language: searchParamsForApi.language,
  };

  const maxScore = result?.results.reduce(
    (max, item) => Math.max(max, item.score),
    0,
  ) ?? 0;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-6 sm:px-6">
      <SearchField initialValue={query} placeholder="Search the index..." />
      <p className="font-mono text-[11px] text-ink-faint" aria-hidden="true">
        / to search · j/k to browse · x for X-ray · Cmd/Ctrl+K commands
      </p>

      {query.trim() === "" ? (
        <p className="text-sm text-ink-muted" role="status">
          Enter a query above to search the index.
        </p>
      ) : error ? (
        <div
          className="glass rounded-xl border-error/40 p-5"
          role="alert"
        >
          <h1 className="text-base font-semibold text-error">
            Search failed
          </h1>
          <p className="mt-1 text-sm text-ink-muted">{error.message}</p>
          <p className="mt-1 font-mono text-xs text-ink-faint">
            code: {error.code}
            {error.status > 0 ? ` - HTTP ${error.status}` : ""}
          </p>
          {error.code === "semantic_unavailable" ? (
            <p className="mt-3 text-sm text-ink-muted">
              Semantic retrieval is not available in this deployment. Install
              the semantic extra (<code className="font-mono">pip install
              &apos;.[semantic]&apos;</code>) - or keep using the lexical
              methods, which need no model.
            </p>
          ) : (
            <p className="mt-3 text-sm text-ink-muted">
              Is the backend running? Start everything with{" "}
              <code className="font-mono">make dev</code>, or the API alone
              with <code className="font-mono">uvicorn</code>, then retry.
            </p>
          )}
        </div>
      ) : result ? (
        <>
          <QueryAnatomyStrip
            anatomy={result.query}
            baseParams={{ ...baseParams, method }}
          />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-sm text-ink-muted" role="status">
                <strong className="font-mono text-ink">{result.total}</strong>{" "}
                {result.total === 1 ? "result" : "results"}
                {" · took "}
                <span className="font-mono">
                  {result.took_ms.toFixed(2)} ms
                </span>
              </p>
              <StageStrip stages={result.stages} />
            </div>

            <ModeSelector
              baseParams={{ ...baseParams }}
              method={method}
            />
          </div>

          <p className="text-sm">
            <Link
              href={`/compare?q=${encodeURIComponent(query)}&methods=${method === "bm25" ? "bm25,hybrid" : `bm25,${method}`}`}
              className="text-accent-text underline underline-offset-2"
            >
              Compare methods side by side for this query
            </Link>
          </p>

          <FilterPanel
            query={query}
            method={method}
            values={{
              domain: searchParamsForApi.domain,
              date_from: searchParamsForApi.date_from,
              date_to: searchParamsForApi.date_to,
              content_kind: searchParamsForApi.content_kind,
              language: searchParamsForApi.language,
            }}
          />

          {result.results.length === 0 ? (
            <div className="glass rounded-xl p-6 text-center" role="status">
              <p className="text-base font-medium text-ink">
                No results for{" "}
                <span className="font-mono">{result.query.effective}</span>
              </p>
              <p className="mt-1 text-sm text-ink-muted">
                {result.query.corrections.length > 0
                  ? "Even after correcting the spelling, nothing matches. "
                  : ""}
                Try a shorter query, a different method, or clear the
                filters.
              </p>
              <div className="mt-4 flex flex-wrap justify-center gap-2">
                {(["bm25", "tfidf", "boolean"] as SearchMethod[])
                  .filter((candidate) => candidate !== method)
                  .map((candidate) => (
                    <Link
                      key={candidate}
                      href={searchPageHref({
                        ...baseParams,
                        method: candidate,
                        page: 1,
                      })}
                      className="glass rounded-md px-3 py-1.5 text-sm text-ink"
                    >
                      Try {candidate}
                    </Link>
                  ))}
                <Link
                  href={searchPageHref({ query, method, page: 1 })}
                  className="glass rounded-md px-3 py-1.5 text-sm text-ink"
                >
                  Clear filters
                </Link>
              </div>
            </div>
          ) : (
            <>
              <ol className="flex flex-col gap-3" aria-label="Search results">
                {result.results.map((item, index) => (
                  <li key={item.doc_id}>
                    <ResultCard
                      item={item}
                      rank={index}
                      maxScore={maxScore}
                      documentHref={`/documents/${encodeURIComponent(item.doc_id)}?q=${encodeURIComponent(result.query.effective)}`}
                    />
                  </li>
                ))}
              </ol>

              <Pagination
                baseParams={baseParams}
                page={result.page}
                pageSize={result.page_size}
                total={result.total}
              />
            </>
          )}
        </>
      ) : null}
    </div>
  );
}