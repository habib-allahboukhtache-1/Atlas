import Link from "next/link";

/**
 * Example queries (PLAN 2.4 A), each tagged with the retrieval method
 * it showcases. These are real queries verified against the sample
 * fixture corpus (they return real results, not empty pages), so the
 * first impression of ATLAS is a first impression of real behavior -
 * including the misspelling that demonstrates query correction.
 */

interface Example {
  query: string;
  method: "boolean" | "tfidf" | "bm25" | "hybrid";
  note: string;
}

const EXAMPLES: Example[] = [
  {
    query: "telescope",
    method: "bm25",
    note: "BM25 relevance ranking",
  },
  {
    query: '"radio telescope"',
    method: "boolean",
    note: 'exact phrase - Boolean "AND" semantics',
  },
  {
    query: "galaxy survey",
    method: "tfidf",
    note: "classic TF-IDF ranking",
  },
  {
    query: "observatry",
    method: "bm25",
    note: "misspelled on purpose - watch the correction",
  },
  {
    query: "light from distant stars",
    method: "hybrid",
    note: "meaning-based - BM25 + vector fused",
  },
];

export function ExampleQueries() {
  return (
    <nav aria-label="Example queries" className="w-full">
      <ul className="flex flex-col gap-1.5">
        {EXAMPLES.map((example) => (
          <li key={example.query}>
            <Link
              href={`/search?q=${encodeURIComponent(example.query)}&method=${example.method}`}
              className="glass group flex items-baseline justify-between gap-3 rounded-lg px-4 py-2 transition-colors hover:border-edge"
            >
              <span className="truncate font-mono text-sm text-ink">
                {example.query}
              </span>
              <span className="shrink-0 text-right">
                {/* Neutral ink, never the accent: per PLAN 2.2 color
                    means relevance, and a method tag is a label. */}
                <span className="font-mono text-[10px] uppercase tracking-wider text-ink-muted">
                  {example.method}
                </span>
                <span className="ml-2 hidden text-xs text-ink-faint sm:inline">
                  {example.note}
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}