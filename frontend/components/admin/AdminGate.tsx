"use client";

/**
 * Auth gate + shared control-room building blocks (ADR 027).
 *
 * `AdminGate` renders its children only when a session token exists;
 * otherwise it redirects to /admin/login. The API still enforces auth
 * on every call - this is convenience, never the security boundary.
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getToken } from "@/lib/admin";

export function AdminGate({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (getToken()) {
      setReady(true);
    } else {
      router.replace("/admin/login");
    }
  }, [router]);

  if (!ready) {
    return (
      <p className="font-mono text-xs text-ink-faint" role="status">
        Checking admin session...
      </p>
    );
  }
  return <>{children}</>;
}

export function useAdminData<T>(
  fetcher: () => Promise<T>,
  deps: unknown[] = [],
): {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
} {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let stale = false;
    setLoading(true);
    fetcher()
      .then((value) => {
        if (!stale) {
          setData(value);
          setError(null);
        }
      })
      .catch((caught: unknown) => {
        if (!stale) {
          setError(caught instanceof Error ? caught.message : "Unexpected error.");
        }
      })
      .finally(() => {
        if (!stale) setLoading(false);
      });
    return () => {
      stale = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tick, ...deps]);

  return { data, error, loading, reload: () => setTick((n) => n + 1) };
}

export function Panel({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="glass rounded-xl p-4 sm:p-5">
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      {subtitle && <p className="mt-0.5 text-xs text-ink-faint">{subtitle}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

export function Stat({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div className="glass rounded-lg px-3 py-2">
      <p className="text-[10px] uppercase tracking-[0.15em] text-ink-faint">{label}</p>
      <p className="font-mono text-lg text-ink">{value}</p>
      {hint && <p className="text-[11px] text-ink-faint">{hint}</p>}
    </div>
  );
}

/** A tiny SVG sparkline on the design tokens (no charting dependency). */
export function Sparkline({
  values,
  label,
  height = 36,
}: {
  values: number[];
  label: string;
  height?: number;
}) {
  if (values.length === 0) {
    return <p className="text-xs text-ink-faint">no data yet</p>;
  }
  const width = 240;
  const max = Math.max(...values, 1);
  const step = values.length > 1 ? width / (values.length - 1) : width;
  const points = values
    .map((value, i) => `${(i * step).toFixed(1)},${(height - (value / max) * (height - 4) - 2).toFixed(1)}`)
    .join(" ");
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${width} ${height}`}
      className="h-9 w-full max-w-60"
      preserveAspectRatio="none"
    >
      <polyline
        points={points}
        fill="none"
        stroke="var(--atlas-accent)"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** Horizontal bar list for distributions (method usage, domains...). */
export function BarList({
  rows,
  unit = "",
}: {
  rows: { label: string; value: number }[];
  unit?: string;
}) {
  if (rows.length === 0) {
    return <p className="text-xs text-ink-faint">no data yet</p>;
  }
  const max = Math.max(...rows.map((row) => row.value), 1);
  return (
    <ul className="flex flex-col gap-1.5">
      {rows.map((row) => (
        <li key={row.label} className="grid grid-cols-[minmax(6rem,auto)_1fr_auto] items-center gap-2">
          <span className="truncate font-mono text-xs text-ink" title={row.label}>
            {row.label}
          </span>
          <span className="h-2 overflow-hidden rounded-full bg-edge" aria-hidden="true">
            <span
              className="block h-full rounded-full bg-accent"
              style={{ width: `${Math.round((row.value / max) * 100)}%` }}
            />
          </span>
          <span className="font-mono text-xs text-ink-muted">
            {row.value}
            {unit}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** The visible honesty label every dashboard that may hold synthetic traffic shows. */
export function SyntheticBadge({ includeSynthetic }: { includeSynthetic: boolean }) {
  return (
    <span
      className={
        includeSynthetic
          ? "rounded-md bg-accent-soft px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-accent-text"
          : "rounded-md px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-ink-faint ring-1 ring-edge"
      }
    >
      {includeSynthetic ? "includes synthetic traffic" : "real traffic only"}
    </span>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="glass rounded-lg border-error/40 p-3" role="alert">
      <p className="text-sm text-error">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-2 rounded-md bg-accent-soft px-2 py-1 text-xs font-medium text-accent-text"
        >
          Retry
        </button>
      )}
    </div>
  );
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return "n/a";
  return value.toLocaleString("en-US", { maximumFractionDigits: 4 });
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined) return "n/a";
  return `${value.toFixed(1)} ms`;
}
