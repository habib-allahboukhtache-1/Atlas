"use client";

import {
  ErrorNote,
  Panel,
  useAdminData,
} from "@/components/admin/AdminGate";
import { adminApi } from "@/lib/admin";

/**
 * Configuration: the typed, validated settings the API is running with,
 * read-only (secrets redacted server-side). v0.4 changes nothing at
 * runtime - every setting is deployment configuration applied at
 * startup - so there are no write controls and nothing to log.
 */

function Value({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return <span className="font-mono text-[11px] text-ink-faint">null</span>;
  }
  if (typeof value === "object") {
    return (
      <div className="ml-3 border-l border-edge pl-2">
        {Object.entries(value as Record<string, unknown>).map(([key, nested]) => (
          <div key={key} className="py-0.5">
            <span className="font-mono text-[11px] text-ink-muted">{key}: </span>
            <Value value={nested} />
          </div>
        ))}
      </div>
    );
  }
  return (
    <span className="break-all font-mono text-[11px] text-ink">
      {String(value)}
    </span>
  );
}

export default function AdminConfigPage() {
  const { data, error, reload } = useAdminData(() => adminApi.config(), []);

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight text-ink">Configuration</h1>
      {error && <ErrorNote message={error} onRetry={reload} />}
      <Panel
        title="Effective settings"
        subtitle={
          data
            ? `${data.note} (${data.read_only ? "read-only" : "some settings writable"})`
            : "loading..."
        }
      >
        {!data ? (
          <p className="text-xs text-ink-faint" role="status">
            Loading settings...
          </p>
        ) : (
          <div className="grid gap-x-8 gap-y-1 md:grid-cols-2">
            {Object.entries(data.settings).map(([section, value]) => (
              <div key={section} className="py-1">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-faint">
                  {section}
                </h3>
                <Value value={value} />
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}
