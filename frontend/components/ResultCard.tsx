"use client";

/**
 * One search result card (PLAN 2.4 B): title, source + date,
 * highlighted snippet, the relevance fingerprint (score bar), and
 * the X-ray expansion - the real per-component score breakdown from
 * `explain=true`, every value straight from the scoring pipeline.
 *
 * The accent color appears ONLY where it means relevance: the score
 * bar, the snippet highlights (<mark>, see globals.css) and the
 * X-ray component bars. Everything else is neutral ink.
 */

import { useState } from "react";
import Link from "next/link";
import type { ResultItem } from "@/lib/api";
import { HighlightedText } from "./HighlightedText";

function formatDate(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export function ResultCard({
  item,
  rank,
  maxScore,
  documentHref,
}: {
  item: ResultItem;
  rank: number;
  maxScore: number;
  documentHref: string;
}) {
  const [xrayOpen, setXrayOpen] = useState(false);
  const pct = maxScore > 0 ? Math.round((item.score / maxScore) * 100) : 0;
  const title = item.title ?? "Untitled document";
  const date = formatDate(item.published_at);
  const explanation = item.explanation ?? [];
  const maxComponent = explanation.reduce(
    (max, component) => Math.max(max, Math.abs(component.value)),
    0,
  );
  const xrayId = `xray-${item.doc_id}`;

  return (
    <article
      data-result-index={rank}
      className="glass rounded-xl p-4 motion-safe:animate-rise sm:p-5"
      style={{ animationDelay: `${Math.min(rank * 40, 400)}ms` }}
    >
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-base font-semibold leading-snug">
          <Link href={documentHref} className="text-ink hover:underline">
            {title}
          </Link>
        </h2>
        <span
          className="shrink-0 font-mono text-sm text-ink"
          aria-label={`Relevance score ${item.score.toFixed(4)}`}
        >
          {item.score.toFixed(4)}
        </span>
      </div>

      {/* Relevance fingerprint: score relative to the top result. */}
      <div
        className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-edge"
        role="img"
        aria-label={`Score ${item.score.toFixed(4)}, ${pct} percent of the top result`}
      >
        <div
          className="h-full rounded-full bg-accent transition-[width] duration-200"
          style={{ width: `${pct}%` }}
        />
      </div>

      <p className="mt-2 flex flex-wrap gap-x-2 font-mono text-xs text-ink-faint">
        <span>{item.source}</span>
        {date && <span aria-label={`Published ${date}`}>{date}</span>}
        <span>{item.content_kind}</span>
        {item.language && <span>{item.language}</span>}
      </p>

      {item.snippet ? (
        <p className="mt-2 text-sm leading-relaxed text-ink-muted">
          {item.snippet.truncated_start && <span aria-hidden="true">...</span>}
          <HighlightedText
            text={item.snippet.text}
            ranges={item.snippet.highlights}
          />
          {item.snippet.truncated_end && <span aria-hidden="true">...</span>}
        </p>
      ) : (
        <p className="mt-2 text-sm italic text-ink-faint">
          No snippet available - this document&apos;s cleaned content could
          not be read.
        </p>
      )}

      {explanation.length > 0 && (
        <div className="mt-3">
          <button
            type="button"
            aria-expanded={xrayOpen}
            aria-controls={xrayId}
            onClick={() => setXrayOpen((open) => !open)}
            className="rounded-md px-2 py-1 font-mono text-xs text-accent-text hover:bg-accent-soft"
          >
            {xrayOpen ? "Hide X-ray" : "X-ray: why this rank?"}
          </button>
          {xrayOpen && (
            <div
              id={xrayId}
              className="mt-2 rounded-lg border border-edge bg-canvas/60 p-3"
              role="region"
              aria-label={`Score breakdown for ${title}`}
            >
              <ul className="flex flex-col gap-2">
                {explanation.map((component) => {
                  const componentPct =
                    maxComponent > 0
                      ? Math.round(
                          (Math.abs(component.value) / maxComponent) * 100,
                        )
                      : 0;
                  // The name prefix says which stage produced the value:
                  // term@field = BM25, semantic = vector, rrf/weighted/
                  // fusion = fusion, rerank = cross-encoder delta.
                  const group = component.name.includes("@")
                    ? "bm25"
                    : component.name.split(/[._]/)[0] ?? "other";
                  return (
                    <li key={component.name}>
                      <div className="flex items-baseline justify-between gap-3">
                        <span className="font-mono text-xs text-ink">
                          {component.name}
                          <span className="ml-2 text-[10px] uppercase tracking-wider text-ink-faint">
                            {group}
                          </span>
                        </span>
                        <span className="font-mono text-xs text-ink-muted">
                          {component.value.toFixed(4)}
                        </span>
                      </div>
                      <div
                        className="mt-1 h-1 w-full overflow-hidden rounded-full bg-edge"
                        role="img"
                        aria-label={`${component.name} contributes ${component.value.toFixed(4)}`}
                      >
                        <div
                          className="h-full rounded-full bg-accent"
                          style={{ width: `${componentPct}%` }}
                        />
                      </div>
                      <p className="mt-0.5 font-mono text-[11px] leading-snug text-ink-faint">
                        {component.detail}
                      </p>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>
      )}
    </article>
  );
}