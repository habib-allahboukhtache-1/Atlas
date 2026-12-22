"use client";

import Link from "next/link";
import {
  BarList,
  ErrorNote,
  Panel,
  Sparkline,
  Stat,
  formatMs,
  formatNumber,
  useAdminData,
} from "@/components/admin/AdminGate";
import { adminApi } from "@/lib/admin";

/**
 * Overview (PLAN 2.4 H): health lights, search latency sparkline,
 * queue depth, index size, recent failures - every value from the real
 * admin analytics API.
 */
export default function AdminOverviewPage() {
  const health = useAdminData(() => adminApi.health(), []);
  const search = useAdminData(() => adminApi.searchAnalytics(), []);
  const index = useAdminData(() => adminApi.indexAnalytics(), []);

  const data = health.data;
  const latency = search.data?.latency_by_method ?? [];
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight text-ink">Overview</h1>

      {health.error && <ErrorNote message={health.error} onRetry={health.reload} />}
      {!data && !health.error && (
        <p className="font-mono text-xs text-ink-faint" role="status">
          Loading real system state...
        </p>
      )}

      {data && (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat
              label="API"
              value="up"
              hint={`${data.requests_total} requests this process`}
            />
            <Stat
              label="Workers"
              value={data.workers_alive === null ? "n/a" : String(data.workers_alive)}
              hint="live heartbeats"
            />
            <Stat
              label="Error rate"
              value={`${(data.error_rate * 100).toFixed(2)}%`}
              hint={`${data.errors_total} 5xx`}
            />
            <Stat
              label="Index"
              value={`${formatNumber(data.index.num_docs)} docs`}
              hint={`manifest v${data.index.manifest_version}`}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Search latency" subtitle="measured per request, ms">
              {latency.length === 0 ? (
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
                    {latency.map((row) => (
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
              <div className="mt-3">
                <Sparkline
                  values={(search.data?.series ?? []).map((entry) => entry.count)}
                  label="Searches per time bucket"
                />
                <p className="mt-1 text-[11px] text-ink-faint">
                  searches per bucket - {search.data?.total_searches ?? 0} in the last 24 h
                </p>
              </div>
            </Panel>

            <Panel title="Queue depth" subtitle="live from the job queue">
              {data.queue_depth ? (
                <BarList
                  rows={Object.entries(data.queue_depth).map(([label, value]) => ({
                    label,
                    value,
                  }))}
                />
              ) : (
                <p className="text-xs text-ink-faint">no queue configured</p>
              )}
              <Link
                href="/admin/crawl"
                className="mt-3 inline-block text-xs text-accent-text underline underline-offset-2"
              >
                Crawl management
              </Link>
            </Panel>

            <Panel title="Recent failures" subtitle="dead-lettered jobs, latest first">
              {data.latest_failures.length === 0 ? (
                <p className="text-xs text-ink-faint">no failures</p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {data.latest_failures.map((failure) => (
                    <li key={failure.id} className="rounded-md bg-canvas/70 p-2 ring-1 ring-edge">
                      <p className="font-mono text-xs text-ink">
                        {failure.job_type} · attempts {failure.attempts}
                      </p>
                      <p className="mt-0.5 break-words text-[11px] text-error">
                        {failure.error ?? "unknown error"}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>

            <Panel title="Index size" subtitle="live index">
              {index.data ? (
                <dl className="grid grid-cols-2 gap-2 text-xs">
                  <div>
                    <dt className="text-ink-faint">documents</dt>
                    <dd className="font-mono text-ink">{formatNumber(index.data.num_docs)}</dd>
                  </div>
                  <div>
                    <dt className="text-ink-faint">segments</dt>
                    <dd className="font-mono text-ink">{index.data.segments.length}</dd>
                  </div>
                  <div>
                    <dt className="text-ink-faint">vocabulary</dt>
                    <dd className="font-mono text-ink">{formatNumber(index.data.vocabulary_size)}</dd>
                  </div>
                  <div>
                    <dt className="text-ink-faint">on disk</dt>
                    <dd className="font-mono text-ink">
                      {(index.data.disk_bytes / 1024).toFixed(1)} KiB
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="text-xs text-ink-faint">no data yet</p>
              )}
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
