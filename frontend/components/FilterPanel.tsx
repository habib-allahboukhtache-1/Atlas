import type { SearchMethod } from "@/lib/api";

/**
 * Metadata filters (ADR 016): domain, date range, content kind and
 * language, applied by the backend BEFORE ranking, so counts and
 * scores stay true. A plain GET form: submitting resets to page 1
 * and preserves the query + method as hidden fields - every filtered
 * view is a copyable permalink.
 */

interface FilterValues {
  domain?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  content_kind?: string | null;
  language?: string | null;
}

export function FilterPanel({
  query,
  method,
  values,
}: {
  query: string;
  method: SearchMethod;
  values: FilterValues;
}) {
  const active = Boolean(
    values.domain ||
      values.date_from ||
      values.date_to ||
      values.content_kind ||
      values.language,
  );

  return (
    <details className="glass rounded-xl p-4" open={active}>
      <summary className="cursor-pointer text-sm font-medium text-ink">
        Filters{active ? " (active)" : ""}
      </summary>
      <form
        action="/search"
        method="get"
        className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3"
      >
        <input type="hidden" name="q" value={query} />
        <input type="hidden" name="method" value={method} />

        <label className="flex flex-col gap-1 text-xs text-ink-muted">
          Domain
          <input
            type="text"
            name="domain"
            defaultValue={values.domain ?? ""}
            placeholder="e.g. example.com"
            className="glass rounded-md px-2 py-1.5 font-mono text-sm text-ink placeholder:text-ink-faint"
          />
        </label>

        <label className="flex flex-col gap-1 text-xs text-ink-muted">
          Published from
          <input
            type="date"
            name="date_from"
            defaultValue={values.date_from ?? ""}
            className="glass rounded-md px-2 py-1.5 font-mono text-sm text-ink"
          />
        </label>

        <label className="flex flex-col gap-1 text-xs text-ink-muted">
          Published to
          <input
            type="date"
            name="date_to"
            defaultValue={values.date_to ?? ""}
            className="glass rounded-md px-2 py-1.5 font-mono text-sm text-ink"
          />
        </label>

        <label className="flex flex-col gap-1 text-xs text-ink-muted">
          Document type
          <input
            type="text"
            name="content_kind"
            defaultValue={values.content_kind ?? ""}
            placeholder="e.g. text/html"
            className="glass rounded-md px-2 py-1.5 font-mono text-sm text-ink placeholder:text-ink-faint"
          />
        </label>

        <label className="flex flex-col gap-1 text-xs text-ink-muted">
          Language
          <input
            type="text"
            name="language"
            defaultValue={values.language ?? ""}
            placeholder="e.g. en"
            className="glass rounded-md px-2 py-1.5 font-mono text-sm text-ink placeholder:text-ink-faint"
          />
        </label>

        <div className="flex items-end gap-2">
          <button
            type="submit"
            className="rounded-md bg-accent-soft px-3 py-1.5 text-sm font-medium text-accent-text"
          >
            Apply filters
          </button>
          {active && (
            <a
              href={`/search?q=${encodeURIComponent(query)}&method=${method}`}
              className="rounded-md px-2 py-1.5 text-sm text-ink-muted hover:text-ink"
            >
              Clear
            </a>
          )}
        </div>
      </form>
      <p className="mt-2 text-xs text-ink-faint">
        Filters narrow the candidate set before ranking, so scores are
        never distorted by filtering.
      </p>
    </details>
  );
}