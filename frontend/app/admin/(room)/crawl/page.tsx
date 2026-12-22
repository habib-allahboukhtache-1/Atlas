"use client";

import { useState } from "react";
import {
  BarList,
  ErrorNote,
  Panel,
  Stat,
  formatNumber,
  useAdminData,
} from "@/components/admin/AdminGate";
import { adminApi, type AdminJob } from "@/lib/admin";

/**
 * Crawl management: the live job feed, per-domain distribution and
 * status distribution from real crawl events, plus the operator
 * controls (pause/resume/retry/purge) calling the real endpoints.
 */
export default function AdminCrawlPage() {
  const analytics = useAdminData(() => adminApi.crawlAnalytics(), []);
  const jobs = useAdminData(() => adminApi.jobs(), []);
  const [actionError, setActionError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  async function act(name: string, action: () => Promise<string>) {
    setActionError(null);
    setNote(null);
    try {
      setNote(await action());
      jobs.reload();
      analytics.reload();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : `${name} failed.`);
    }
  }

  const data = analytics.data;
  const listing = jobs.data;
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight text-ink">Crawl management</h1>

      {(analytics.error || jobs.error) && (
        <ErrorNote message={analytics.error ?? jobs.error ?? ""} onRetry={analytics.reload} />
      )}
      {actionError && <ErrorNote message={actionError} />}
      {note && (
        <p className="font-mono text-xs text-accent-text" role="status">
          {note}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => act("pause", async () => ((await adminApi.pauseCrawl()).paused ? "queue paused - running jobs finish, no new claims" : ""))}
          className="rounded-md px-3 py-1.5 text-xs font-medium text-ink-muted ring-1 ring-edge hover:text-ink"
        >
          Pause
        </button>
        <button
          type="button"
          onClick={() => act("resume", async () => ((await adminApi.resumeCrawl()).paused ? "" : "queue resumed"))}
          className="rounded-md px-3 py-1.5 text-xs font-medium text-ink-muted ring-1 ring-edge hover:text-ink"
        >
          Resume
        </button>
        <button
          type="button"
          onClick={() => act("purge", async () => {
            const result = await adminApi.purgeJobs("dead");
            return `purged ${result.purged} dead job(s)`;
          })}
          className="rounded-md px-3 py-1.5 text-xs font-medium text-ink-muted ring-1 ring-edge hover:text-ink"
        >
          Purge dead
        </button>
      </div>

      {data && (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="URLs processed" value={formatNumber(data.urls_processed)} hint="in the window" />
            <Stat label="Success" value={String(data.success)} hint={`${data.not_modified} not modified`} />
            <Stat label="Failures" value={String(data.failures)} hint={`${data.blocked} robots-blocked`} />
            <Stat
              label="Throughput"
              value={`${data.throughput_per_second.toFixed(3)}/s`}
              hint="processed per wall second"
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="HTTP status distribution" subtitle="real crawl outcomes">
              <BarList
                rows={data.status_distribution.map((entry) => ({
                  label: String(entry.status),
                  value: entry.count,
                }))}
              />
            </Panel>
            <Panel title="Per-domain distribution" subtitle="crawl events per domain">
              <BarList
                rows={data.domain_distribution.map((entry) => ({
                  label: entry.domain,
                  value: entry.count,
                }))}
              />
            </Panel>
            <Panel title="Queue" subtitle="live job statuses">
              {data.queue ? (
                <BarList
                  rows={Object.entries(data.queue).map(([label, value]) => ({ label, value }))}
                />
              ) : (
                <p className="text-xs text-ink-faint">no queue configured</p>
              )}
            </Panel>
            <Panel title="Outcomes" subtitle="fetched / not_modified / blocked / error">
              <BarList
                rows={data.outcome_distribution.map((entry) => ({
                  label: entry.outcome,
                  value: entry.count,
                }))}
              />
            </Panel>
          </div>
        </>
      )}

      <Panel title="Job feed" subtitle="latest jobs from the real queue (newest first)">
        {!listing ? (
          <p className="text-xs text-ink-faint" role="status">
            Loading jobs...
          </p>
        ) : listing.jobs.length === 0 ? (
          <p className="text-xs text-ink-faint">no jobs yet</p>
        ) : (
          <ul className="flex flex-col gap-1">
            {listing.jobs.map((job: AdminJob) => (
              <li
                key={job.id}
                className="flex flex-wrap items-baseline justify-between gap-2 rounded-md px-1 py-0.5 font-mono text-[11px] odd:bg-canvas/50"
              >
                <span className="text-ink">
                  {job.job_type} <span className="text-ink-faint">{job.id.slice(0, 8)}</span>
                </span>
                <span className="flex items-center gap-3">
                  <span className={job.status === "dead" ? "text-error" : "text-ink-muted"}>
                    {job.status}
                  </span>
                  <span className="text-ink-faint">
                    {job.attempts}/{job.max_attempts}
                  </span>
                  <button
                    type="button"
                    disabled={job.status !== "dead"}
                    onClick={() =>
                      act("retry-one", async () => {
                        const result = await adminApi.retryJob(job.id);
                        return `re-queued ${result.job_id.slice(0, 8)} (${result.status})`;
                      })
                    }
                    className="rounded px-1 text-[10px] text-accent-text underline underline-offset-2 disabled:text-ink-faint disabled:no-underline"
                  >
                    retry
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
