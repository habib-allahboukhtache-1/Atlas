import Link from "next/link";
import type { Metadata } from "next";
import { CompareColumns } from "@/components/CompareColumns";
import { SearchField } from "@/components/SearchField";
import {
  ApiError,
  getSearch,
  type SearchMethod,
  type SearchResponse,
} from "@/lib/api";

/**
 * Compare view (PLAN 2.4 D, Phase 7): 2-3 retrieval methods side by
 * side for the same query, each column a real /api/v1/search
 * response, with connecting lines between shared documents and
 * "only here" badges. Method choice lives in the URL
 * (`?methods=bm25,hybrid`) so every comparison is a permalink.
 */

export const metadata: Metadata = {
  title: "Compare methods - ATLAS",
};

const LABELS: Record<SearchMethod, string> = {
  bm25: "BM25 (lexical)",
  bm25f: "BM25F (lexical)",
  tfidf: "TF-IDF (lexical)",
  boolean: "Boolean (lexical)",
  semantic: "Semantic (vector)",
  hybrid: "Hybrid (RRF)",
  hybrid_rerank: "Hybrid + Rerank",
};

const ALL: SearchMethod[] = [
  "bm25",
  "bm25f",
  "tfidf",
  "boolean",
  "semantic",
  "hybrid",
  "hybrid_rerank",
];

function parseMethods(value: string | undefined): SearchMethod[] {
  const requested = (value ?? "")
    .split(",")
    .map((raw) => raw.trim())
    .filter((raw): raw is SearchMethod => (ALL as string[]).includes(raw));
  const unique = [...new Set(requested)];
  if (unique.length < 2) return ["bm25", "hybrid"];
  return unique.slice(0, 3);
}

export default async function ComparePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const first = (value: string | string[] | undefined) =>
    Array.isArray(value) ? value[0] : value;
  const query = first(params.q) ?? "";
  const methods = parseMethods(first(params.methods));

  const columns = await Promise.all(
    methods.map(async (method) => {
      let response: SearchResponse | null = null;
      let error: string | null = null;
      if (query.trim() !== "") {
        try {
          response = await getSearch({ query, method, explain: false });
        } catch (caught) {
          error =
            caught instanceof ApiError
              ? `${caught.message}${caught.status ? ` (${caught.code}, HTTP ${caught.status})` : ""}`
              : "Could not reach the ATLAS backend.";
        }
      }
      return { method, label: LABELS[method], response, error };
    }),
  );

  function toggleHref(method: SearchMethod): string {
    const next = methods.includes(method)
      ? methods.filter((candidate) => candidate !== method)
      : [...methods, method];
    const kept = next.length >= 2 ? next : [...next, method === "bm25" ? "hybrid" : "bm25"];
    return `/compare?q=${encodeURIComponent(query)}&methods=${kept.slice(0, 3).join(",")}`;
  }

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4 px-4 py-6 sm:px-6">
      <SearchField
        initialValue={query}
        placeholder="Compare methods for a query..."
      />
      <p className="font-mono text-[11px] text-ink-faint" aria-hidden="true">
        The field searches; pick methods below to compare the same query.
      </p>

      <nav aria-label="Methods to compare" className="flex flex-wrap items-center gap-1">
        <span className="mr-2 text-xs text-ink-muted">
          Comparing ({methods.length}/3):
        </span>
        {ALL.map((method) => {
          const active = methods.includes(method);
          return (
            <Link
              key={method}
              href={toggleHref(method)}
              aria-pressed={active}
              className={
                active
                  ? "rounded-md bg-accent-soft px-2.5 py-1 text-xs font-semibold text-accent-text"
                  : "rounded-md px-2.5 py-1 text-xs text-ink-muted hover:bg-surface hover:text-ink"
              }
            >
              {LABELS[method]}
            </Link>
          );
        })}
      </nav>

      {query.trim() === "" ? (
        <p className="text-sm text-ink-muted" role="status">
          Enter a query above to compare methods.
        </p>
      ) : (
        <CompareColumns
          columns={columns}
          documentHrefBase={`/documents`}
        />
      )}
    </div>
  );
}