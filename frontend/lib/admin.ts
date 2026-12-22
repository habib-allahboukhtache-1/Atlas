/**
 * Control-room client (Phase 9, ADR 027).
 *
 * The Phase 8 bearer tokens ARE the session: the login screen stores
 * the token in sessionStorage (dies with the tab - never localStorage,
 * never a cookie), and every admin call sends it. The API enforces
 * roles; the UI only hides what the token cannot do.
 *
 * No mock data lives here: every method calls the real admin API and
 * every page renders whatever it returns (or an honest error/empty
 * state).
 */

import { API_BASE } from "./api";

export const TOKEN_KEY = "atlas-admin-token";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string): void {
  window.sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  window.sessionStorage.removeItem(TOKEN_KEY);
}

export class AdminApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, detail: string) {
    super(detail);
    this.name = "AdminApiError";
    this.status = status;
    this.code = code;
  }
}

async function adminFetch<T>(
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      cache: "no-store",
    });
  } catch {
    throw new AdminApiError(0, "network_error", "Could not reach the ATLAS backend.");
  }
  if (!response.ok) {
    let code = "internal_error";
    let detail = `Request failed with status ${response.status}.`;
    try {
      const body = (await response.json()) as { detail?: string; code?: string };
      if (typeof body.code === "string") code = body.code;
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // Non-JSON error body: keep the generic shape.
    }
    throw new AdminApiError(response.status, code, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

// -- response shapes the pages render (subset of the API) --------------------

export interface SearchAnalytics {
  window: { from: string; to: string; bucket_seconds: number };
  include_synthetic: boolean;
  query_text_stored: boolean;
  total_searches: number;
  series: { bucket: string; count: number }[];
  top_queries: { query: string; count: number }[];
  zero_result_queries: { query: string; count: number }[];
  method_usage: { method: string; count: number }[];
  latency_by_method: {
    method: string;
    n: number;
    p50_ms: number;
    p95_ms: number;
    p99_ms: number;
  }[];
  cache_hit_rate: number | null;
  click_through_rate: number | null;
}

export interface IndexAnalytics {
  num_docs: number;
  manifest_version: number;
  commit_hash: string;
  vocabulary_size: number;
  postings: number;
  disk_bytes: number;
  segments: { name: string; bytes: number; documents: number; modified: string }[];
  fields: Record<
    string,
    { doc_count: number; total_tokens: number; avg_length: number }
  >;
  documents_per_domain: { domain: string; documents: number }[];
  version_history_note: string;
}

export interface CrawlAnalytics {
  window: { from: string; to: string };
  urls_processed: number;
  success: number;
  not_modified: number;
  blocked: number;
  failures: number;
  status_distribution: { status: number; count: number }[];
  outcome_distribution: { outcome: string; count: number }[];
  domain_distribution: { domain: string; count: number }[];
  throughput_per_second: number;
  queue: {
    queued: number;
    running: number;
    failed: number;
    succeeded: number;
    dead: number;
  } | null;
}

export interface HealthAnalytics {
  workers_alive: number | null;
  queue_depth: Record<string, number> | null;
  error_rate: number;
  requests_total: number;
  errors_total: number;
  latest_failures: {
    id: string;
    job_type: string;
    error: string | null;
    attempts: number;
    updated_at: string;
  }[];
  index: { num_docs: number; segments: number; manifest_version: number };
}

export interface EvaluationEntry {
  id: string;
  path: string;
  dataset: string | null;
  method: string | null;
  split: string | null;
  k: number | null;
  git_commit: string | null;
  timestamp: string | null;
  ndcg: number | null;
  mrr: number | null;
  map: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  failures: number | null;
}

export interface EvaluationDiff {
  a: { path: string; method: string | null };
  b: { path: string; method: string | null };
  shared_queries: number;
  mean_delta: number | null;
  worst: { query_id: string; a: number; b: number; delta: number }[];
  best: { query_id: string; a: number; b: number; delta: number }[];
}

export interface AdminJob {
  id: string;
  job_type: string;
  status: string;
  attempts: number;
  max_attempts: number;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface JobsListing {
  jobs: AdminJob[];
  stats: { queued: number; running: number; failed: number; succeeded: number; dead: number };
}

export interface AdminDocument {
  id: string;
  title: string | null;
  source: string;
  content_kind: string;
  language: string | null;
  extraction_status: string;
  published_at: string | null;
  updated_at: string;
}

export interface LabParams {
  benchmark_dir: string;
  dataset: string;
  split: string;
  method: string;
  k: number;
  k1: number;
  b: number;
  title_weight: number;
  body_weight: number;
  fusion_weight: number;
  rerank_depth: number;
  latency_warmup: number;
  latency_repeats: number;
}

export interface LabReport {
  params: LabParams;
  split_note: string;
  metrics: {
    ndcg: number | null;
    mrr: number | null;
    map: number | null;
    p10: number | null;
    baseline_ndcg: number | null;
    baseline_mrr: number | null;
    baseline_map: number | null;
  };
  latency: { p50_ms: number; p95_ms: number; p99_ms: number };
  failures: number;
  stamps: {
    dataset: string;
    git_commit: string;
    timestamp: string;
    index_num_docs: number;
  };
  per_query: {
    query_id: string;
    query_text: string;
    method: number;
    baseline: number;
    delta: number;
  }[];
  wins: number;
  losses: number;
  ties: number;
}

export type LabPoll =
  | { ready: true; job_id: string; report: LabReport }
  | {
      ready: false;
      job_id: string;
      status: string;
      attempts: number;
      error: string | null;
    };

export const adminApi = {
  config: () =>
    adminFetch<{ read_only: boolean; note: string; settings: Record<string, unknown> }>(
      "/api/v1/admin/config",
    ),
  searchAnalytics: (params: URLSearchParams = new URLSearchParams()) =>
    adminFetch<SearchAnalytics>(`/api/v1/admin/analytics/search?${params}`),
  indexAnalytics: () => adminFetch<IndexAnalytics>("/api/v1/admin/analytics/index"),
  crawlAnalytics: () => adminFetch<CrawlAnalytics>("/api/v1/admin/analytics/crawl"),
  health: () => adminFetch<HealthAnalytics>("/api/v1/admin/analytics/health"),
  evaluation: () =>
    adminFetch<{ reports: EvaluationEntry[] }>("/api/v1/admin/analytics/evaluation"),
  evaluationDiff: (a: string, b: string) =>
    adminFetch<EvaluationDiff>(
      `/api/v1/admin/analytics/evaluation/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`,
    ),
  documents: (status?: string) =>
    adminFetch<{ total: number; documents: AdminDocument[] }>(
      `/api/v1/admin/documents${status ? `?status=${encodeURIComponent(status)}` : ""}`,
    ),
  recrawl: (docId: string) =>
    adminFetch<{ job_id: string; url: string }>(
      `/api/v1/admin/documents/${encodeURIComponent(docId)}/recrawl`,
      { method: "POST" },
    ),
  mergeIndex: () =>
    adminFetch<{ segments_before: number; segments_after: number; manifest_version: number }>(
      "/api/v1/admin/index/merge",
      { method: "POST" },
    ),
  rebuildIndex: () =>
    adminFetch<{ job_id: string; status: string }>("/api/v1/admin/index/rebuild", {
      method: "POST",
    }),
  pauseCrawl: () =>
    adminFetch<{ paused: boolean }>("/api/v1/admin/crawl/pause", { method: "POST" }),
  resumeCrawl: () =>
    adminFetch<{ paused: boolean }>("/api/v1/admin/crawl/resume", { method: "POST" }),
  jobs: (query = "") =>
    adminFetch<JobsListing>(`/api/v1/admin/crawl/jobs${query ? `?${query}` : ""}`),
  retryJob: (jobId: string) =>
    adminFetch<{ job_id: string; status: string }>(
      `/api/v1/admin/crawl/jobs/${encodeURIComponent(jobId)}/retry`,
      { method: "POST" },
    ),
  purgeJobs: (status?: string) =>
    adminFetch<{ purged: number }>(
      `/api/v1/admin/crawl/jobs/purge${status ? `?status=${encodeURIComponent(status)}` : ""}`,
      { method: "POST" },
    ),
  labRun: (params: LabParams) =>
    adminFetch<{ job_id: string; status: string }>(
      "/api/v1/admin/analytics/evaluation/run",
      { method: "POST", body: params },
    ),
  labReport: (jobId: string) =>
    adminFetch<LabPoll>(
      `/api/v1/admin/analytics/evaluation/reports/${encodeURIComponent(jobId)}`,
    ),
  labHistory: () =>
    adminFetch<{ reports: { job_id: string; params: LabParams; metrics: LabReport["metrics"] }[] }>(
      "/api/v1/admin/analytics/evaluation/lab",
    ),
};
