import Link from "next/link";
import {
  searchPageHref,
  type QueryAnatomy,
  type SearchMethod,
  type SearchParams,
} from "@/lib/api";

/**
 * The query anatomy strip (PLAN 2.4 B): exactly how ATLAS understood
 * the query - tokens with their stems, detected phrases, spelling
 * corrections (with undo) and synonym expansions (each removable).
 *
 * Removal/undo rebuilds an explicit query from the anatomy: the
 * effective OR-joined terms minus the removed piece. An explicit
 * query (it contains OR) bypasses correction/expansion on the
 * backend, so the removal is real, not cosmetic - and the new
 * anatomy on the next page proves it. A single remaining term is
 * duplicated (`term OR term`) to stay explicit; ranking is
 * unaffected for the one-term case beyond the score shown.
 */

function explicitQuery(terms: string[]): string {
  const unique = [...new Set(terms.filter(Boolean))];
  if (unique.length === 0) return "";
  if (unique.length === 1) return `${unique[0]} OR ${unique[0]}`;
  return unique.join(" OR ");
}

export function QueryAnatomyStrip({
  anatomy,
  baseParams,
}: {
  anatomy: QueryAnatomy;
  baseParams: Omit<SearchParams, "query" | "page"> & { method: SearchMethod };
}) {
  const effectiveTerms = anatomy.effective
    .split(/\s+OR\s+/)
    .map((term) => term.trim())
    .filter(Boolean);

  function hrefForTerms(terms: string[]): string | null {
    const query = explicitQuery(terms);
    if (!query) return null;
    return searchPageHref({ ...baseParams, query, page: 1 });
  }

  const hasCorrections = anatomy.corrections.length > 0;
  const hasExpansions = anatomy.expansions.length > 0;
  const changed =
    anatomy.effective !== anatomy.original &&
    (anatomy.adapted || hasCorrections || hasExpansions);

  return (
    <section
      aria-label="How your query was understood"
      className="glass rounded-xl p-4"
    >
      {changed && (
        <p className="text-sm text-ink">
          Showing results for{" "}
          <strong className="font-mono font-semibold">
            {anatomy.effective}
          </strong>
          {hasCorrections && (
            <>
              {" "}
              <span className="text-ink-muted">
                (corrected from{" "}
                <span className="font-mono">{anatomy.original}</span>)
              </span>{" "}
              {(() => {
                // Undo: put the pre-correction stems back, explicitly.
                const undone = effectiveTerms.map((term) => {
                  const correction = anatomy.corrections.find(
                    (c) => c.corrected === term,
                  );
                  if (!correction) return term;
                  const token = anatomy.tokens.find(
                    (t) => t.word === correction.original,
                  );
                  return token?.stem ?? correction.original;
                });
                const href = hrefForTerms(undone);
                return href ? (
                  <Link
                    href={href}
                    className="font-medium text-accent-text underline underline-offset-2"
                  >
                    search instead for {anatomy.original}
                  </Link>
                ) : null;
              })()}
            </>
          )}
          {!hasCorrections && anatomy.adapted && (
            <span className="text-ink-muted">
              {" "}
              (interpreted from <span className="font-mono">{anatomy.original}</span>)
            </span>
          )}
        </p>
      )}

      {anatomy.tokens.length > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-ink-faint">
            Tokens
          </span>
          {anatomy.tokens.map((token, index) => (
            <span
              key={`${token.word}-${index}`}
              className="rounded-md bg-canvas/70 px-2 py-0.5 font-mono text-xs text-ink ring-1 ring-edge"
              title={`Stem: ${token.stem}`}
            >
              {token.word}
              <span className="text-ink-faint"> -&gt; {token.stem}</span>
            </span>
          ))}
        </div>
      )}

      {anatomy.phrases.length > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-ink-faint">
            Phrases
          </span>
          {anatomy.phrases.map((phrase) => (
            <span
              key={phrase}
              className="rounded-md bg-canvas/70 px-2 py-0.5 font-mono text-xs text-ink ring-1 ring-edge"
            >
              &quot;{phrase}&quot;
            </span>
          ))}
        </div>
      )}

      {hasCorrections && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-ink-faint">
            Corrected
          </span>
          {anatomy.corrections.map((correction) => (
            <span
              key={`${correction.original}-${correction.corrected}`}
              className="rounded-md bg-accent-soft px-2 py-0.5 font-mono text-xs text-accent-text"
            >
              {correction.original} -&gt; {correction.corrected}
            </span>
          ))}
        </div>
      )}

      {anatomy.embedding_model && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-ink-faint">
            Embeddings
          </span>
          <span className="rounded-md bg-canvas/70 px-2 py-0.5 font-mono text-xs text-ink ring-1 ring-edge">
            {anatomy.embedding_model}
            {anatomy.embedding_version && (
              <span className="text-ink-faint"> · {anatomy.embedding_version}</span>
            )}
          </span>
        </div>
      )}

      {hasExpansions && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-ink-faint">
            Expanded
          </span>
          {anatomy.expansions.map((expansion) => (
            <span
              key={expansion.term}
              className="inline-flex items-center gap-1 rounded-md bg-canvas/70 py-0.5 pl-2 pr-1 font-mono text-xs text-ink ring-1 ring-edge"
            >
              {expansion.term}: {expansion.variants.join(", ")}
              {expansion.variants.map((variant) => {
                const href = hrefForTerms(
                  effectiveTerms.filter((term) => term !== variant),
                );
                return href ? (
                  <Link
                    key={variant}
                    href={href}
                    aria-label={`Remove expansion ${variant} and re-run search`}
                    title={`Remove ${variant}`}
                    className="rounded px-1 text-ink-faint hover:text-error"
                  >
                    x
                  </Link>
                ) : null;
              })}
            </span>
          ))}
        </div>
      )}
    </section>
  );
}