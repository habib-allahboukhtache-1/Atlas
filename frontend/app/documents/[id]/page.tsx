import Link from "next/link";
import type { Metadata } from "next";
import { HighlightedText } from "@/components/HighlightedText";
import { ResultCard } from "@/components/ResultCard";
import {
  ApiError,
  getDocument,
  getSimilar,
  type DocumentResponse,
  type SimilarResponse,
} from "@/lib/api";
import { extractQueryTerms, highlightRangesForTerms } from "@/lib/highlight";

/**
 * Document page (PLAN 2.4 E, Phase 6 scope): metadata, the cleaned
 * content with the searched terms highlighted, and lexically
 * similar documents. No embedding neighborhood map - that arrives
 * with Phase 7 vectors; similarity here is BM25 over the document's
 * own top terms and is labelled lexical everywhere it appears.
 */

export const metadata: Metadata = {
  title: "Document - ATLAS",
};

function formatDateTime(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function MetaRow({ label, value }: { label: string; value: string | null }) {
  if (!value) return null;
  return (
    <div className="flex gap-3 py-1">
      <dt className="w-36 shrink-0 text-xs font-medium uppercase tracking-wider text-ink-faint">
        {label}
      </dt>
      <dd className="min-w-0 break-words font-mono text-sm text-ink">{value}</dd>
    </div>
  );
}

export default async function DocumentPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { id } = await params;
  const sp = await searchParams;
  const qParam = Array.isArray(sp.q) ? sp.q[0] : sp.q;

  let document: DocumentResponse | null = null;
  let error: ApiError | null = null;
  try {
    document = await getDocument(id);
  } catch (caught) {
    error =
      caught instanceof ApiError
        ? caught
        : new ApiError(0, "network_error", "Could not reach the ATLAS backend.");
  }

  if (error || !document) {
    const notFound = error?.code === "not_found";
    return (
      <div className="mx-auto w-full max-w-2xl px-4 py-16 sm:px-6">
        <div className="glass rounded-xl p-6" role="alert">
          <h1 className="text-lg font-semibold text-error">
            {notFound ? "Document not found" : "Could not load this document"}
          </h1>
          <p className="mt-1 text-sm text-ink-muted">{error?.message}</p>
          <p className="mt-1 font-mono text-xs text-ink-faint">
            code: {error?.code}
            {error && error.status > 0 ? ` - HTTP ${error.status}` : ""}
          </p>
          <p className="mt-4 text-sm">
            <Link href="/" className="text-accent-text underline underline-offset-2">
              Back to search
            </Link>
          </p>
        </div>
      </div>
    );
  }

  let similar: SimilarResponse | null = null;
  try {
    similar = await getSimilar(document.id, 5);
  } catch {
    similar = null; // The document itself is the page; similars are a bonus.
  }

  const terms = extractQueryTerms(qParam ?? "");
  const ranges = document.body
    ? highlightRangesForTerms(document.body, terms)
    : [];
  const title = document.title ?? "Untitled document";
  const maxSimilarScore = similar?.results.reduce(
    (max, item) => Math.max(max, item.score),
    0,
  ) ?? 0;

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-6 px-4 py-6 sm:px-6">
      {qParam && (
        <p className="text-sm">
          <Link
            href={`/search?q=${encodeURIComponent(qParam)}`}
            className="text-accent-text underline underline-offset-2"
          >
            Back to results for{" "}
            <span className="font-mono">{qParam}</span>
          </Link>
        </p>
      )}

      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-ink">
          {title}
        </h1>
        {document.description && (
          <p className="mt-2 text-sm leading-relaxed text-ink-muted">
            {document.description}
          </p>
        )}
      </header>

      <section
        aria-label="Document metadata"
        className="glass rounded-xl p-4"
      >
        <dl>
          <MetaRow label="Source" value={document.canonical_source} />
          <MetaRow label="Author" value={document.author} />
          <MetaRow label="Language" value={document.language} />
          <MetaRow label="Published" value={formatDateTime(document.published_at)} />
          <MetaRow label="Type" value={document.content_kind} />
          <MetaRow label="Source system" value={document.source_system} />
          <MetaRow label="Extraction" value={document.extraction_status} />
          <MetaRow label="Content hash" value={document.content_hash} />
          <MetaRow label="Indexed" value={formatDateTime(document.created_at)} />
        </dl>
        {document.headings.length > 0 && (
          <div className="mt-3 border-t border-edge pt-3">
            <h2 className="text-xs font-medium uppercase tracking-wider text-ink-faint">
              Headings
            </h2>
            <ul className="mt-1 list-inside list-disc text-sm text-ink-muted">
              {document.headings.map((heading, index) => (
                <li key={`${heading}-${index}`}>{heading}</li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <section aria-label="Document content" className="glass rounded-xl p-4 sm:p-6">
        {document.body ? (
          <>
            {terms.length > 0 && (
              <p className="mb-3 font-mono text-xs text-ink-faint" role="status">
                {ranges.length} highlighted{" "}
                {ranges.length === 1 ? "match" : "matches"} for{" "}
                {terms.join(", ")}
              </p>
            )}
            <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-ink">
              <HighlightedText text={document.body} ranges={ranges} />
            </p>
          </>
        ) : (
          <p className="text-sm italic text-ink-faint" role="status">
            This document&apos;s cleaned content is unavailable on disk
            (extraction status:{" "}
            <span className="font-mono not-italic">
              {document.extraction_status}
            </span>
            ). Its metadata above is real; no content is fabricated.
          </p>
        )}
      </section>

      {similar && (
        <section aria-label="Similar documents">
          <h2 className="text-base font-semibold text-ink">
            Similar documents{" "}
            <span className="font-mono text-xs font-normal uppercase tracking-wider text-ink-faint">
              lexical
            </span>
          </h2>
          <p className="mt-1 text-sm text-ink-muted">
            Matched by BM25 over this document&apos;s most frequent
            terms -{" "}
            <span className="font-mono text-xs">
              {similar.terms.join(", ")}
            </span>
            . Similarity here is lexical only; semantic neighbours are a
            separate, labelled feature (parking lot).
          </p>
          {similar.results.length === 0 ? (
            <p className="mt-3 text-sm text-ink-faint" role="status">
              No other document shares these terms.
            </p>
          ) : (
            <ol className="mt-3 flex flex-col gap-3">
              {similar.results.map((item, index) => (
                <li key={item.doc_id}>
                  <ResultCard
                    item={item}
                    rank={index}
                    maxScore={maxSimilarScore}
                    documentHref={`/documents/${encodeURIComponent(item.doc_id)}`}
                  />
                </li>
              ))}
            </ol>
          )}
        </section>
      )}
    </div>
  );
}