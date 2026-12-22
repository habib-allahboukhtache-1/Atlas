"use client";

import { useState } from "react";
import Link from "next/link";
import {
  ErrorNote,
  Panel,
  formatNumber,
  useAdminData,
} from "@/components/admin/AdminGate";
import { adminApi } from "@/lib/admin";

/**
 * Documents: the real metadata store - extraction status per
 * document, status filter, and a re-crawl action that enqueues the
 * document's canonical source on the real queue. Missing content and
 * failed extractions are visible, never hidden.
 */
const STATUSES = ["", "extracted", "pending", "failed"];

export default function AdminDocumentsPage() {
  const [status, setStatus] = useState("");
  const { data, error, reload } = useAdminData(
    () => adminApi.documents(status || undefined),
    [status],
  );
  const [note, setNote] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold tracking-tight text-ink">Documents</h1>
        <label className="flex items-center gap-2 text-xs text-ink-muted">
          Extraction status
          <select
            value={status}
            onChange={(event) => setStatus(event.target.value)}
            className="glass rounded-md px-2 py-1 font-mono text-xs text-ink"
          >
            {STATUSES.map((value) => (
              <option key={value} value={value}>
                {value || "all"}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && <ErrorNote message={error} onRetry={reload} />}
      {actionError && <ErrorNote message={actionError} />}
      {note && (
        <p className="font-mono text-xs text-accent-text" role="status">
          {note}
        </p>
      )}

      <Panel
        title="Metadata store"
        subtitle={
          data
            ? `${formatNumber(data.total)} document(s) stored${status ? `, showing ${status}` : ""}`
            : "loading..."
        }
      >
        {data && data.documents.length === 0 ? (
          <p className="text-xs text-ink-faint">no data yet</p>
        ) : (
          data && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-ink-faint">
                  <tr>
                    <th className="py-1 pr-3">title</th>
                    <th className="pr-3">source</th>
                    <th className="pr-3">kind</th>
                    <th className="pr-3">status</th>
                    <th className="pr-3">updated</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.documents.map((document) => (
                    <tr key={document.id} className="odd:bg-canvas/50">
                      <td className="max-w-52 truncate py-1 pr-3 text-ink" title={document.title ?? ""}>
                        <Link
                          href={`/documents/${encodeURIComponent(document.id)}`}
                          className="hover:underline"
                        >
                          {document.title ?? "(untitled)"}
                        </Link>
                      </td>
                      <td className="max-w-52 truncate pr-3 font-mono text-[11px] text-ink-muted" title={document.source}>
                        {document.source}
                      </td>
                      <td className="pr-3 font-mono text-[11px] text-ink-muted">
                        {document.content_kind}
                      </td>
                      <td className="pr-3">
                        <span
                          className={
                            document.extraction_status === "failed"
                              ? "font-mono text-[11px] text-error"
                              : "font-mono text-[11px] text-ink-muted"
                          }
                        >
                          {document.extraction_status}
                        </span>
                      </td>
                      <td className="pr-3 font-mono text-[11px] text-ink-faint">
                        {document.updated_at.slice(0, 19)}
                      </td>
                      <td>
                        <button
                          type="button"
                          onClick={async () => {
                            setActionError(null);
                            setNote(null);
                            try {
                              const result = await adminApi.recrawl(document.id);
                              setNote(`re-crawl enqueued: ${result.job_id} for ${result.url}`);
                            } catch (caught) {
                              setActionError(
                                caught instanceof Error ? caught.message : "re-crawl failed",
                              );
                            }
                          }}
                          className="rounded px-1 text-[10px] text-accent-text underline underline-offset-2"
                        >
                          re-crawl
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}
      </Panel>
    </div>
  );
}
