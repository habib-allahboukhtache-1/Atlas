"use client";

import Link from "next/link";
import { useState } from "react";
import {
  BarList,
  ErrorNote,
  Panel,
  Sparkline,
  Stat,
  SyntheticBadge,
  formatMs,
  useAdminData,
} from "@/components/admin/AdminGate";
import { adminApi } from "@/lib/admin";

/**
 * Search analytics: real event aggregates over a time window -
 * time series, method usage, latency percentiles by method, top and
 * zero-result queries (each zero-result query links into the Compare
 * view to investigate it), cache hit rate and CTR. The synthetic
 * filter is visible and defaults to including (the load script is the
 * only source of synthetic traffic).
 */
export default function AdminSearchPage() {
  const [includeSynthetic, setIncludeSynthetic] = useState(true);
  const params = new URLSearchParams({ include_synthetic: String(includeSynthetic) });
  const { data, error, reload } = useAdminData(
    () => adminApi.searchAnalytics(params),
    [includeSynthetic],
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold tracking-tight text-ink">Search analytics</h1>
        <div className="flex items-center gap-2">
          <SyntheticBadge includeSynthetic={includeSynthetic} />
          <label className="flex items-center gap-1.5 text-xs text-ink-muted">
            <input
              type="checkbox"
              checked={!includeSynthetic}
              onChange={(event) => setIncludeSynthetic(!event.target.checked)}
            />
            hide synthetic traffic
          </label>
        </div>
      </div>

      {error && <ErrorNote message={error} onRetry={reload} />}
      {!data && !error && (
        <p className="font-mono text-xs text-ink-faint" role="status">
          Loading real events...
        </p>
      )}

      {data && (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="Searches" value={String(data.total_searches)} hint="in the window" />
            <Stat
              label="Cache hit rate"
              value={data.cache_hit_rate === null ? "n/a" : `${(data.cache_hit_rate * 100).toFixed(1)}%`}
              hint="served from the LRU"
            />
            <Stat
              label="Click-through"
              value={
                data.click_through_rate === null
                  ? "n/a"
                  : `${(data.click_through_rate * 100).toFixed(1)}%`
              }
              hint="searches with a click"
            />
            <Stat
              label="Query text"
              value={data.query_text_stored ? "stored" : "hashed"}
              hint={data.query_text_stored ? "operator flag on" : "privacy default"}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Search volume" subtitle={`per ${data.window.bucket_seconds} s bucket`}>
              <Sparkline
                values={data.series.map((entry) => entry.count)}
                label="Searches per bucket"
              />
              <p className="mt-1 font-mono text-[11px] text-ink-faint">
                {data.series.length} bucket(s) with traffic
              </p>
            </Panel>

            <Panel title="Method usage" subtitle="searches per retrieval method">
              <BarList
                rows={data.method_usage.map((entry) => ({
                  label: entry.method,
                  value: entry.count,
                }))}
              />
            </Panel>

            <Panel title="Latency by method" subtitle="exact percentiles from stored events">
              {data.latency_by_method.length === 0 ? (
                <p className="text-xs text-ink-faint">no data yet</p>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="text-ink-faint">
                    <tr>
                      <th className="py-1">method</th>
                      <th>n</th>
                      <th>P50</th>
                      <th>P95</th>
                      <th>P99</th>
                    </tr>
                  </thead>
                  <tbody className="font-mono text-ink">
                    {data.latency_by_method.map((row) => (
                      <tr key={row.method}>
                        <td className="py-0.5">{row.method}</td>
                        <td>{row.n}</td>
                        <td>{formatMs(row.p50_ms)}</td>
                        <td>{formatMs(row.p95_ms)}</td>
                        <td>{formatMs(row.p99_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Panel>

            <Panel title="Top queries" subtitle="by search count (hashed unless text storage is on)">
              <BarList
                rows={data.top_queries.map((entry) => ({
                  label: entry.query,
                  value: entry.count,
                }))}
              />
            </Panel>

            <Panel
              title="Zero-result queries"
              subtitle="the queries the index could not answer - investigate one"
            >
              {data.zero_result_queries.length === 0 ? (
                <p className="text-xs text-ink-faint">no data yet</p>
              ) : (
                <ul className="flex flex-col gap-1.5">
                  {data.zero_result_queries.map((entry) => (
                    <li key={entry.query} className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-xs text-ink">{entry.query}</span>
                      <span className="flex shrink-0 items-center gap-2">
                        <span className="font-mono text-[11px] text-ink-faint">{entry.count}x</span>
                        <Link
                          href={`/compare?q=${encodeURIComponent(entry.query)}&methods=bm25,semantic,hybrid`}
                          className="text-[11px] text-accent-text underline underline-offset-2"
                        >
                          investigate
                        </Link>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
