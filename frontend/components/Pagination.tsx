import Link from "next/link";
import { searchPageHref, type SearchParams } from "@/lib/api";

/**
 * Pagination over the real total: previous/next plus a window of
 * page numbers, all plain links (back/forward and permalinks work).
 * The backend's result-window limit (page * page_size <= 1000) is an
 * honest 422 if exceeded - the error state says so.
 */

export function Pagination({
  baseParams,
  page,
  pageSize,
  total,
}: {
  baseParams: Omit<SearchParams, "page" | "page_size">;
  page: number;
  pageSize: number;
  total: number;
}) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  if (totalPages <= 1) return null;

  const pages: number[] = [];
  for (
    let candidate = Math.max(1, page - 2);
    candidate <= Math.min(totalPages, page + 2);
    candidate++
  ) {
    pages.push(candidate);
  }

  function href(targetPage: number): string {
    return searchPageHref({
      ...baseParams,
      page: targetPage,
      page_size: pageSize,
    });
  }

  return (
    <nav
      aria-label="Results pages"
      className="flex flex-wrap items-center justify-center gap-1.5"
    >
      {page > 1 ? (
        <Link
          href={href(page - 1)}
          className="glass rounded-md px-3 py-1.5 text-sm text-ink"
          aria-label="Previous page"
        >
          Prev
        </Link>
      ) : (
        <span className="rounded-md px-3 py-1.5 text-sm text-ink-faint" aria-disabled="true">
          Prev
        </span>
      )}

      {pages.map((candidate) =>
        candidate === page ? (
          <span
            key={candidate}
            aria-current="page"
            className="rounded-md bg-accent-soft px-3 py-1.5 font-mono text-sm font-semibold text-accent-text"
          >
            {candidate}
          </span>
        ) : (
          <Link
            key={candidate}
            href={href(candidate)}
            className="glass rounded-md px-3 py-1.5 font-mono text-sm text-ink"
          >
            {candidate}
          </Link>
        ),
      )}

      {page < totalPages ? (
        <Link
          href={href(page + 1)}
          className="glass rounded-md px-3 py-1.5 text-sm text-ink"
          aria-label="Next page"
        >
          Next
        </Link>
      ) : (
        <span className="rounded-md px-3 py-1.5 text-sm text-ink-faint" aria-disabled="true">
          Next
        </span>
      )}

      <span className="ml-2 font-mono text-xs text-ink-faint">
        page {page} of {totalPages}
      </span>
    </nav>
  );
}