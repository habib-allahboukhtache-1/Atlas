import { ExampleQueries } from "@/components/ExampleQueries";
import { SearchField } from "@/components/SearchField";
import { StatChips } from "@/components/StatChips";

/**
 * Home (PLAN 2.4 A): one large search field centered on a calm
 * canvas, live index stats from the real /api/v1/index/stats
 * response, and example queries tagged with the method they
 * showcase. The index constellation from the PLAN is parked (it
 * needs embeddings, Phase 7); the calm canvas is the honest stand-in.
 */
export default function HomePage() {
  return (
    <div className="mx-auto flex min-h-[calc(100dvh-8rem)] w-full max-w-2xl flex-col items-center justify-center gap-8 px-4 pb-16 sm:px-6">
      <div className="text-center">
        <p className="font-mono text-xs tracking-[0.3em] text-ink-faint">
          ATLAS
        </p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
          Lexical search you can see inside
        </h1>
        <p className="mt-2 text-sm text-ink-muted">
          Every score, snippet and statistic in this UI comes from the real
          index.
        </p>
      </div>

      <SearchField
        large
        autoFocus
        placeholder="Search the index - try &quot;observatry&quot;"
      />

      <StatChips />

      <ExampleQueries />
    </div>
  );
}