"use client";

/**
 * Side-by-side method comparison (PLAN 2.4 D, Phase 7).
 *
 * Each column is one method's real ranked result list for the same
 * query; connecting lines join the same document across adjacent
 * columns (drawn from measured DOM positions, recomputed on resize).
 * Heavily crossing lines = the methods disagree. Documents found by
 * only one method carry an "only here" badge.
 *
 * Color means something: a document present in EVERY column gets the
 * accent line; partially shared documents get a neutral faint line.
 * Lines are decorative (aria-hidden) - the badges and the per-column
 * lists carry the same information to assistive tech.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import type { SearchResponse } from "@/lib/api";

interface CompareColumn {
  method: string;
  label: string;
  response: SearchResponse | null;
  error: string | null;
}

interface Line {
  key: string;
  docId: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  sharedByAll: boolean;
}

export function CompareColumns({
  columns,
  documentHrefBase,
}: {
  columns: CompareColumn[];
  documentHrefBase: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [lines, setLines] = useState<Line[]>([]);

  // doc -> columns it appears in (from the real rendered lists).
  const docColumns = new Map<string, number[]>();
  columns.forEach((column, colIndex) => {
    for (const item of column.response?.results ?? []) {
      const list = docColumns.get(item.doc_id) ?? [];
      if (!list.includes(colIndex)) list.push(colIndex);
      docColumns.set(item.doc_id, list);
    }
  });

  const recompute = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;
    const containerRect = container.getBoundingClientRect();
    const next: Line[] = [];
    for (let col = 0; col < columns.length - 1; col++) {
      const cardsIn = new Map<string, HTMLElement>();
      const cardsOut = new Map<string, HTMLElement>();
      container
        .querySelectorAll<HTMLElement>(`[data-col="${col}"] [data-doc]`)
        .forEach((el) => cardsIn.set(el.dataset.doc ?? "", el));
      container
        .querySelectorAll<HTMLElement>(`[data-col="${col + 1}"] [data-doc]`)
        .forEach((el) => cardsOut.set(el.dataset.doc ?? "", el));
      for (const [docId, elA] of cardsIn) {
        const elB = cardsOut.get(docId);
        if (!elB) continue;
        const rectA = elA.getBoundingClientRect();
        const rectB = elB.getBoundingClientRect();
        next.push({
          key: `${col}:${docId}`,
          docId,
          x1: rectA.right - containerRect.left,
          y1: rectA.top + rectA.height / 2 - containerRect.top,
          x2: rectB.left - containerRect.left,
          y2: rectB.top + rectB.height / 2 - containerRect.top,
          sharedByAll: (docColumns.get(docId)?.length ?? 0) === columns.length,
        });
      }
    }
    setLines(next);
    // docColumns is rebuilt each render; the callback keys off columns.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [columns]);

  useEffect(() => {
    recompute();
    const container = containerRef.current;
    if (!container) return;
    const observer = new ResizeObserver(() => recompute());
    observer.observe(container);
    window.addEventListener("resize", recompute);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", recompute);
    };
  }, [recompute]);

  const gridCols =
    columns.length === 2
      ? "grid-cols-1 sm:grid-cols-2"
      : "grid-cols-1 sm:grid-cols-3";

  return (
    <div ref={containerRef} className="relative">
      <svg
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 hidden h-full w-full sm:block"
      >
        {lines.map((line) => (
          <path
            key={line.key}
            data-connection={line.docId}
            d={`M ${line.x1} ${line.y1} C ${line.x1 + 40} ${line.y1}, ${line.x2 - 40} ${line.y2}, ${line.x2} ${line.y2}`}
            fill="none"
            stroke={
              line.sharedByAll ? "var(--atlas-accent)" : "var(--atlas-surface-border)"
            }
            strokeOpacity={line.sharedByAll ? 0.5 : 1}
            strokeWidth={line.sharedByAll ? 1.5 : 1}
          />
        ))}
      </svg>

      <div className={`grid gap-6 ${gridCols}`}>
        {columns.map((column, colIndex) => (
          <section
            key={column.method}
            data-col={colIndex}
            aria-label={`${column.label} results`}
            className="relative min-w-0"
          >
            <h2 className="font-mono text-sm font-semibold text-ink">
              {column.label}
              {column.response && (
                <span className="ml-2 font-normal text-ink-faint">
                  {column.response.total} results ·{" "}
                  {column.response.took_ms.toFixed(1)} ms
                </span>
              )}
            </h2>

            {column.error ? (
              <p className="glass mt-2 rounded-lg p-3 text-sm text-error" role="alert">
                {column.error}
              </p>
            ) : (
              <ol className="mt-2 flex flex-col gap-2">
                {(column.response?.results ?? []).map((item, rank) => {
                  const columnsWithDoc = docColumns.get(item.doc_id) ?? [];
                  const onlyHere = columnsWithDoc.length === 1;
                  return (
                    <li
                      key={item.doc_id}
                      data-doc={item.doc_id}
                      className={`glass rounded-lg p-2.5 ${
                        onlyHere ? "border-dashed" : ""
                      }`}
                    >
                      <div className="flex items-baseline gap-2">
                        <span className="font-mono text-[10px] text-ink-faint">
                          {rank + 1}
                        </span>
                        <Link
                          href={`${documentHrefBase}/${encodeURIComponent(item.doc_id)}`}
                          className="min-w-0 flex-1 truncate text-xs font-medium text-ink hover:underline"
                          title={item.title ?? "Untitled document"}
                        >
                          {item.title ?? "Untitled document"}
                        </Link>
                        <span className="shrink-0 font-mono text-[10px] text-ink-muted">
                          {item.score.toFixed(3)}
                        </span>
                      </div>
                      {onlyHere && (
                        <p className="mt-1 font-mono text-[10px] uppercase tracking-wider text-ink-faint">
                          only here
                        </p>
                      )}
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        ))}
      </div>

      {/* Screen-reader summary of the lines' meaning. */}
      <p className="sr-only">
        Documents shared by every method:{" "}
        {[...docColumns.entries()]
          .filter(([, cols]) => cols.length === columns.length)
          .map(([docId]) => docId)
          .join(", ") || "none"}
        . Documents found by only one method carry an "only here" label in
        their column.
      </p>
    </div>
  );
}