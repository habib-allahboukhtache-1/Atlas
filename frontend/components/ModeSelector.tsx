"use client";

/**
 * Retrieval mode selector (PLAN 2.4 B, Phase 7 extension): the four
 * lexical methods plus semantic, hybrid and hybrid + rerank, grouped
 * as Lexical / Semantic.
 *
 * Staged loading (PLAN 2.5): each link renders a pending hint while
 * its navigation is in flight (Next's useLinkStatus), naming the
 * stages that will run for THAT method - "retrieving" for lexical,
 * "embedding + retrieving" for semantic, "retrieving + fusing" for
 * hybrid, and all three for hybrid + rerank. It describes what will
 * run, never fake progress; real per-stage timings come from the API
 * (StageStrip) once the results arrive.
 */

import Link from "next/link";
import { useLinkStatus } from "next/link";
import { searchPageHref, type SearchMethod, type SearchParams } from "@/lib/api";

const LEXICAL: { value: SearchMethod; label: string }[] = [
  { value: "bm25", label: "BM25" },
  { value: "bm25f", label: "BM25F" },
  { value: "tfidf", label: "TF-IDF" },
  { value: "boolean", label: "Boolean" },
];

const SEMANTIC: { value: SearchMethod; label: string }[] = [
  { value: "semantic", label: "Semantic" },
  { value: "hybrid", label: "Hybrid" },
  { value: "hybrid_rerank", label: "Hybrid + Rerank" },
];

const PENDING_HINT: Record<SearchMethod, string> = {
  boolean: "retrieving",
  tfidf: "retrieving",
  bm25: "retrieving",
  bm25f: "retrieving",
  semantic: "embedding + retrieving",
  hybrid: "retrieving + fusing",
  hybrid_rerank: "retrieving + fusing + reranking",
};

function ModeLink({
  href,
  label,
  method,
  active,
}: {
  href: string;
  label: string;
  method: SearchMethod;
  active: boolean;
}) {
  return (
    <Link
      href={href}
      aria-current={active ? "true" : undefined}
      className={
        active
          ? "rounded-md bg-accent-soft px-2.5 py-1 text-xs font-semibold text-accent-text"
          : "rounded-md px-2.5 py-1 text-xs text-ink-muted hover:bg-surface hover:text-ink"
      }
    >
      {label}
      <PendingHint method={method} />
    </Link>
  );
}

function PendingHint({ method }: { method: SearchMethod }) {
  const { pending } = useLinkStatus();
  if (!pending) return null;
  return (
    <span className="ml-1.5 font-mono text-[10px] text-ink-faint" role="status">
      {PENDING_HINT[method]}...
    </span>
  );
}

export function ModeSelector({
  baseParams,
  method,
}: {
  baseParams: Omit<SearchParams, "method" | "page">;
  method: SearchMethod;
}) {
  function group(entries: { value: SearchMethod; label: string }[]) {
    return entries.map((entry) => (
      <ModeLink
        key={entry.value}
        href={searchPageHref({ ...baseParams, method: entry.value, page: 1 })}
        label={entry.label}
        method={entry.value}
        active={entry.value === method}
      />
    ));
  }

  return (
    <nav aria-label="Retrieval method" className="flex flex-wrap items-center gap-1">
      {group(LEXICAL)}
      <span aria-hidden="true" className="mx-1 h-4 w-px bg-edge" />
      {group(SEMANTIC)}
    </nav>
  );
}