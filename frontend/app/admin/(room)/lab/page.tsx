"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  ErrorNote,
  Panel,
  Stat,
  formatMs,
  formatNumber,
} from "@/components/admin/AdminGate";
import { adminApi, type LabParams, type LabPoll, type LabReport } from "@/lib/admin";

/**
 * Search Lab (PLAN 2.4 F, ADR 027): pick a benchmark and method, move
 * the parameters, and run the REAL evaluation runner as a queue job.
 * Progress is the job's real status (queued/running/...), polled from
 * the API - no fake spinner. Results: aggregate metrics vs the bm25
 * baseline plus the per-query wins/losses table; a losing query opens
 * in the Compare view.
 */
const METHODS = [
  "bm25",
  "bm25f",
  "tfidf",
  "boolean",
  "semantic",
  "hybrid",
  "hybrid_rerank",
  "hybrid_weighted",
];

const DEFAULTS: LabParams = {
  benchmark_dir: "benchmarks/fixture",
  dataset: "fixture",
  split: "dev",
  method: "hybrid",
  k: 10,
  k1: 1.5,
  b: 0.75,
  title_weight: 1.0,
  body_weight: 1.0,
  fusion_weight: 0.5,
  rerank_depth: 20,
  latency_warmup: 0,
  latency_repeats: 1,
};

function Slider({
  label,
  value,
  min,
  max,
  step,
  onChange,
  disabled,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
  disabled?: boolean;
}) {
  return (
    <label className="flex flex-col gap-0.5 text-xs text-ink-muted">
      <span className="flex justify-between">
        {label} <span className="font-mono text-ink">{value}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </label>
  );
}

export default function AdminLabPage() {
  const [params, setParams] = useState<LabParams>(DEFAULTS);
  const [jobId, setJobId] = useState<string | null>(null);
  const [poll, setPoll] = useState<LabPoll | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const startedAt = useRef<number | null>(null);

  const running = jobId !== null && poll !== null && !poll.ready;

  // Poll the REAL job status; the elapsed counter is real wall time.
  useEffect(() => {
    if (!jobId || (poll && poll.ready)) return;
    const timer = window.setInterval(async () => {
      if (startedAt.current !== null) {
        setElapsed(Math.round((Date.now() - startedAt.current) / 1000));
      }
      try {
        const next = await adminApi.labReport(jobId);
        setPoll(next);
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : "polling failed");
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [jobId, poll]);

  async function run() {
    setError(null);
    setPoll(null);
    setJobId(null);
    setElapsed(0);
    try {
      const created = await adminApi.labRun(params);
      startedAt.current = Date.now();
      setJobId(created.job_id);
      setPoll({
        ready: false,
        job_id: created.job_id,
        status: created.status,
        attempts: 0,
        error: null,
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "run failed");
    }
  }

  const report: LabReport | null = poll && poll.ready ? poll.report : null;
  const set = (patch: Partial<LabParams>) => setParams({ ...params, ...patch });

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold tracking-tight text-ink">Search Lab</h1>
      <p className="text-xs text-ink-muted">
        Runs the real evaluation runner as a background job. Numbers are
        held-out dev-split metrics unless the split says otherwise.
      </p>

      {error && <ErrorNote message={error} />}

      <div className="grid gap-4 lg:grid-cols-[1fr_2fr]">
        <Panel title="Parameters" subtitle="every slider is a real runner setting">
          <div className="flex flex-col gap-3">
            <label className="flex flex-col gap-0.5 text-xs text-ink-muted">
              Benchmark
              <select
                value={params.benchmark_dir}
                onChange={(event) =>
                  set({
                    benchmark_dir: event.target.value,
                    dataset: event.target.value.includes("scifact") ? "scifact" : "fixture",
                  })
                }
                className="glass rounded-md px-2 py-1 font-mono text-xs text-ink"
              >
                <option value="benchmarks/fixture">fixture (fast)</option>
                <option value="data/benchmarks/scifact/benchmark">SciFact (slow)</option>
              </select>
            </label>
            <label className="flex flex-col gap-0.5 text-xs text-ink-muted">
              Method
              <select
                value={params.method}
                onChange={(event) => set({ method: event.target.value })}
                className="glass rounded-md px-2 py-1 font-mono text-xs text-ink"
              >
                {METHODS.map((method) => (
                  <option key={method} value={method}>
                    {method}
                  </option>
                ))}
              </select>
            </label>
            <Slider label="BM25 k1" value={params.k1} min={0} max={3} step={0.1} onChange={(k1) => set({ k1 })} />
            <Slider label="BM25 b" value={params.b} min={0} max={1} step={0.05} onChange={(b) => set({ b })} />
            <Slider
              label="Title weight"
              value={params.title_weight}
              min={0}
              max={4}
              step={0.25}
              onChange={(title_weight) => set({ title_weight })}
            />
            <Slider
              label="Body weight"
              value={params.body_weight}
              min={0}
              max={4}
              step={0.25}
              onChange={(body_weight) => set({ body_weight })}
            />
            <Slider
              label="Fusion weight (lexical share)"
              value={params.fusion_weight}
              min={0}
              max={1}
              step={0.05}
              onChange={(fusion_weight) => set({ fusion_weight })}
            />
            <Slider
              label="Rerank depth"
              value={params.rerank_depth}
              min={5}
              max={100}
              step={5}
              onChange={(rerank_depth) => set({ rerank_depth })}
            />
            <button
              type="button"
              onClick={run}
              disabled={running}
              className="mt-1 rounded-md bg-accent-soft px-3 py-2 text-sm font-medium text-accent-text disabled:opacity-50"
            >
              {running ? "Running the real evaluation..." : "Run evaluation"}
            </button>
          </div>
        </Panel>

        <div className="flex flex-col gap-4">
          {poll && !poll.ready && !report && (
            <Panel title="Run in progress" subtitle="the job's real status, polled every second">
              <p className="font-mono text-sm text-ink" role="status">
                {poll.status} · {elapsed}s elapsed
              </p>
              <p className="mt-1 font-mono text-[11px] text-ink-faint">
                job {poll.job_id.slice(0, 8)} · attempts {poll.attempts}
                {poll.error ? ` · last error: ${poll.error}` : ""}
              </p>
              <p className="mt-2 text-xs text-ink-muted">
                The worker is running the Phase 5 experiment runner over the
                benchmark right now - this is real progress from the queue, not
                an animation. A fixture run takes seconds; SciFact takes minutes.
              </p>
            </Panel>
          )}

          {report && (
            <>
              <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
                <Stat label="NDCG@k" value={formatNumber(report.metrics.ndcg)} hint={`bm25 ${formatNumber(report.metrics.baseline_ndcg)}`} />
                <Stat label="MRR" value={formatNumber(report.metrics.mrr)} hint={`bm25 ${formatNumber(report.metrics.baseline_mrr)}`} />
                <Stat label="MAP" value={formatNumber(report.metrics.map)} hint={`bm25 ${formatNumber(report.metrics.baseline_map)}`} />
                <Stat label="P@k" value={formatNumber(report.metrics.p10)} />
                <Stat label="P50" value={formatMs(report.latency.p50_ms)} hint={`P95 ${formatMs(report.latency.p95_ms)}`} />
                <Stat label="W/L/T" value={`${report.wins}/${report.losses}/${report.ties}`} hint="vs bm25 per query" />
              </div>
              <Panel
                title={`Per-query results (${report.split_note})`}
                subtitle={`${params.method} vs bm25 baseline · commit ${report.stamps.git_commit.slice(0, 8)} · ${report.stamps.index_num_docs} docs`}
              >
                <div className="grid gap-4 sm:grid-cols-2">
                  {(["losses", "wins"] as const).map((side) => {
                    const rows =
                      side === "losses"
                        ? report.per_query.filter((row) => row.delta < 0).slice(0, 8)
                        : report.per_query.filter((row) => row.delta > 0).slice(-8).reverse();
                    return (
                      <div key={side}>
                        <h3 className="text-xs font-medium text-ink-muted">
                          {side === "losses" ? "Losing queries (worst first)" : "Winning queries"}
                        </h3>
                        {rows.length === 0 ? (
                          <p className="mt-1 text-xs text-ink-faint">none</p>
                        ) : (
                          <ul className="mt-1 flex flex-col gap-1">
                            {rows.map((row) => (
                              <li key={row.query_id} className="text-[11px]">
                                <span className={row.delta < 0 ? "font-mono text-error" : "font-mono text-accent-text"}>
                                  {row.delta >= 0 ? "+" : ""}
                                  {row.delta.toFixed(4)}
                                </span>{" "}
                                <Link
                                  href={`/compare?q=${encodeURIComponent(row.query_text)}&methods=bm25,${params.method === "hybrid_rerank" ? "hybrid_rerank" : params.method === "semantic" ? "semantic" : "hybrid"}`}
                                  className="text-ink underline underline-offset-2 hover:text-accent-text"
                                  title="Open this query in the Compare view"
                                >
                                  {row.query_text.slice(0, 90) || row.query_id}
                                </Link>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    );
                  })}
                </div>
              </Panel>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
