"use client";

import { useState } from "react";
import {
  ErrorNote,
  Panel,
  formatMs,
  formatNumber,
  useAdminData,
} from "@/components/admin/AdminGate";
import { adminApi } from "@/lib/admin";

/**
 * Evaluation history: every committed report (Phase 5/7 runs + Search
 * Lab runs) with its config, commit and metrics, and a per-query diff
 * between any two selected reports.
 */
export default function AdminEvaluationPage() {
  const { data, error, reload } = useAdminData(() => adminApi.evaluation(), []);
  const [selectedA, setSelectedA] = useState<string | null>(null);
  const [selectedB, setSelectedB] = useState<string | null>(null);
  const diff = useAdminData(
    () =>
      selectedA && selectedB
        ? adminApi.evaluationDiff(selectedA, selectedB)
        : Promise.resolve(null),
    [selectedA, selectedB],
  );

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight text-ink">Evaluation history</h1>
      {error && <ErrorNote message={error} onRetry={reload} />}

      <Panel
        title="Reports"
        subtitle="select two to diff - every number is from the stored report"
      >
        {!data ? (
          <p className="text-xs text-ink-faint" role="status">
            Loading reports...
          </p>
        ) : data.reports.length === 0 ? (
          <p className="text-xs text-ink-faint">no data yet</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-ink-faint">
                <tr>
                  <th className="py-1 pr-3">pick</th>
                  <th className="pr-3">method</th>
                  <th className="pr-3">split</th>
                  <th className="pr-3">NDCG@k</th>
                  <th className="pr-3">MRR</th>
                  <th className="pr-3">MAP</th>
                  <th className="pr-3">P50</th>
                  <th className="pr-3">commit</th>
                  <th>timestamp</th>
                </tr>
              </thead>
              <tbody>
                {data.reports.map((report) => (
                  <tr key={report.id} className="odd:bg-canvas/50">
                    <td className="py-1 pr-3">
                      <label className="flex items-center gap-1.5">
                        <input
                          type="radio"
                          name="diff-a"
                          aria-label={`Diff A: ${report.path}`}
                          checked={selectedA === report.path}
                          onChange={() => setSelectedA(report.path)}
                        />
                        <input
                          type="radio"
                          name="diff-b"
                          aria-label={`Diff B: ${report.path}`}
                          checked={selectedB === report.path}
                          onChange={() => setSelectedB(report.path)}
                        />
                      </label>
                    </td>
                    <td className="pr-3 font-mono text-ink">{report.method ?? "?"}</td>
                    <td className="pr-3 font-mono text-ink-muted">{report.split ?? "?"}</td>
                    <td className="pr-3 font-mono text-ink">{formatNumber(report.ndcg)}</td>
                    <td className="pr-3 font-mono text-ink-muted">{formatNumber(report.mrr)}</td>
                    <td className="pr-3 font-mono text-ink-muted">{formatNumber(report.map)}</td>
                    <td className="pr-3 font-mono text-ink-muted">{formatMs(report.p50_ms)}</td>
                    <td className="pr-3 font-mono text-[11px] text-ink-faint">
                      {(report.git_commit ?? "?").slice(0, 8)}
                    </td>
                    <td className="font-mono text-[11px] text-ink-faint">
                      {(report.timestamp ?? "?").slice(0, 19)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {selectedA && selectedB && (
        <Panel
          title="Diff (A vs B, NDCG per query)"
          subtitle={
            diff.data
              ? `${diff.data.a.method ?? "?"} vs ${diff.data.b.method ?? "?"} - ${diff.data.shared_queries} shared quer(ies), mean delta ${diff.data.mean_delta === null ? "n/a" : diff.data.mean_delta.toFixed(4)}`
              : diff.loading
                ? "computing..."
                : (diff.error ?? "")
          }
        >
          {diff.data && (
            <div className="grid gap-4 sm:grid-cols-2">
              {(["worst", "best"] as const).map((side) => (
                <div key={side}>
                  <h3 className="text-xs font-medium text-ink-muted">
                    {side === "worst" ? "B lost most" : "B gained most"}
                  </h3>
                  <ul className="mt-1 flex flex-col gap-0.5 font-mono text-[11px]">
                    {diff.data![side].map((row) => (
                      <li key={row.query_id} className="flex justify-between gap-2">
                        <span className="truncate text-ink">{row.query_id}</span>
                        <span className={row.delta < 0 ? "text-error" : "text-accent-text"}>
                          {row.delta >= 0 ? "+" : ""}
                          {row.delta.toFixed(4)}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </Panel>
      )}
    </div>
  );
}
