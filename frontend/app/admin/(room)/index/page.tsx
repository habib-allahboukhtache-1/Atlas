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
import { adminApi } from "@/lib/admin";

/**
 * Index page: real index analytics (documents, vocabulary, postings,
 * disk usage per segment, average field lengths, documents per domain)
 * plus the merge/rebuild actions calling the real admin endpoints.
 */
export default function AdminIndexPage() {
  const { data, error, reload } = useAdminData(() => adminApi.indexAnalytics(), []);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNote, setActionNote] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function run(name: string, action: () => Promise<string>) {
    setBusy(name);
    setActionError(null);
    setActionNote(null);
    try {
      setActionNote(await action());
      reload();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "Action failed.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight text-ink">Index</h1>

      {error && <ErrorNote message={error} onRetry={reload} />}
      {actionError && <ErrorNote message={actionError} />}
      {actionNote && (
        <p className="font-mono text-xs text-accent-text" role="status">
          {actionNote}
        </p>
      )}

      {data && (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="Documents" value={formatNumber(data.num_docs)} />
            <Stat label="Vocabulary" value={formatNumber(data.vocabulary_size)} hint="unique terms" />
            <Stat label="Postings" value={formatNumber(data.postings)} hint="sum of per-field df" />
            <Stat
              label="Manifest"
              value={`v${data.manifest_version}`}
              hint={`${data.segments.length} segment(s)`}
            />
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() =>
                run("merge", async () => {
                  const result = await adminApi.mergeIndex();
                  return `merged: ${result.segments_before} -> ${result.segments_after} segment(s), manifest v${result.manifest_version}`;
                })
              }
              className="rounded-md bg-accent-soft px-3 py-1.5 text-xs font-medium text-accent-text disabled:opacity-50"
            >
              {busy === "merge" ? "merging (real commit)..." : "Merge segments"}
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() =>
                run("rebuild", async () => {
                  const result = await adminApi.rebuildIndex();
                  return `rebuild job ${result.job_id} (${result.status}) - a worker will run it`;
                })
              }
              className="rounded-md bg-accent-soft px-3 py-1.5 text-xs font-medium text-accent-text disabled:opacity-50"
            >
              {busy === "rebuild" ? "enqueueing..." : "Rebuild index (job)"}
            </button>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Segments" subtitle="one immutable file each, oldest first">
              <table className="w-full text-left text-xs">
                <thead className="text-ink-faint">
                  <tr>
                    <th className="py-1">name</th>
                    <th>docs</th>
                    <th>size</th>
                    <th>modified</th>
                  </tr>
                </thead>
                <tbody className="font-mono text-ink">
                  {data.segments.map((segment) => (
                    <tr key={segment.name}>
                      <td className="py-0.5" title={segment.name}>
                        {segment.name.slice(0, 8)}
                      </td>
                      <td>{segment.documents}</td>
                      <td>{(segment.bytes / 1024).toFixed(1)} KiB</td>
                      <td>{segment.modified}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2 text-[11px] text-ink-faint">{data.version_history_note}</p>
            </Panel>

            <Panel title="Average field lengths" subtitle="tokens per field, live index">
              <BarList
                rows={Object.entries(data.fields).map(([name, field]) => ({
                  label: name,
                  value: Math.round(field.avg_length * 100) / 100,
                }))}
              />
            </Panel>

            <Panel title="Documents per domain" subtitle="from the metadata store">
              <BarList
                rows={data.documents_per_domain.map((entry) => ({
                  label: entry.domain || "(no domain)",
                  value: entry.documents,
                }))}
              />
            </Panel>

            <Panel title="Integrity" subtitle="what the index guarantees">
              <p className="text-xs text-ink-muted">
                Every segment verifies its checksum at open; a corrupt segment
                fails loudly instead of returning wrong results. Commit hash:
              </p>
              <p className="mt-1 break-all font-mono text-[11px] text-ink">{data.commit_hash}</p>
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
