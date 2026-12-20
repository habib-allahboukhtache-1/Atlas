"use client";

/**
 * Live index stats (PLAN 2.4 A): three chips pulled from the real
 * /api/v1/index/stats response. Nothing is rendered until the real
 * numbers arrive - while loading we say "loading", and if the backend
 * is unreachable we say so honestly instead of showing zeros or
 * placeholders. Every value on screen is a real index value.
 */

import { useEffect, useState } from "react";
import { ApiError, getIndexStats, type IndexStats } from "@/lib/api";

type StatsState =
  | { kind: "loading" }
  | { kind: "ok"; stats: IndexStats }
  | { kind: "error"; message: string };

export function StatChips() {
  const [state, setState] = useState<StatsState>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    getIndexStats(controller.signal)
      .then((stats) => setState({ kind: "ok", stats }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const message =
          error instanceof ApiError
            ? error.message
            : "Unexpected error while loading index stats.";
        setState({ kind: "error", message });
      });
    return () => controller.abort();
  }, []);

  if (state.kind === "loading") {
    return (
      <p className="text-xs text-ink-faint" role="status">
        Loading live index stats...
      </p>
    );
  }

  if (state.kind === "error") {
    return (
      <p className="text-xs text-error" role="alert">
        Index stats unavailable - {state.message} Start the backend with{" "}
        <code className="font-mono">make dev</code> (or{" "}
        <code className="font-mono">uvicorn</code>) and reload.
      </p>
    );
  }

  const { stats } = state;
  const totalTokens = Object.values(stats.fields).reduce(
    (sum, field) => sum + field.total_tokens,
    0,
  );

  return (
    <dl className="flex flex-wrap items-stretch justify-center gap-2" aria-label="Live index statistics">
      <StatChip label="documents" value={stats.num_docs} />
      <StatChip label="tokens indexed" value={totalTokens} />
      <StatChip label="segments" value={stats.segment_count} />
    </dl>
  );
}

function StatChip({ label, value }: { label: string; value: number }) {
  return (
    <div className="glass flex min-w-24 flex-col items-center rounded-lg px-4 py-2">
      <dt className="text-[10px] uppercase tracking-[0.15em] text-ink-faint">
        {label}
      </dt>
      <dd className="font-mono text-lg text-ink">{value.toLocaleString("en-US")}</dd>
    </div>
  );
}