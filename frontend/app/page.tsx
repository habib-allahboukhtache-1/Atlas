/**
 * B0 design-system proof page (ADR 017). Chunk B1 replaces this with
 * the real Home screen. It exists to prove the token pipeline works
 * end to end: both themes, the glass box, the single accent, the type
 * stacks and the motion token - with NO invented numbers anywhere.
 */
export default function ProofPage() {
  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-6 px-4 py-16 sm:px-6">
      <div className="glass rounded-xl p-6">
        <p className="font-mono text-xs tracking-[0.25em] text-accent-text">
          ATLAS / PHASE 6
        </p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight">
          Design tokens, live in both themes
        </h1>
        <p className="mt-2 text-sm text-ink-muted">
          This is a scaffold proof, not the product. The real Home screen
          (chunk B1) replaces it. Toggle the theme in the header; the
          choice persists. Press Tab to see the accent focus ring.
        </p>

        <div className="mt-6 flex flex-col gap-3">
          <label className="text-xs font-medium text-ink-muted" htmlFor="proof-input">
            Focus-ring specimen (Tab to me)
          </label>
          <input
            id="proof-input"
            type="text"
            placeholder="Type anything — this goes nowhere yet"
            className="glass rounded-md px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
          />
        </div>

        <div className="mt-6 flex flex-wrap gap-2">
          <button
            type="button"
            className="rounded-md bg-accent-soft px-3 py-1.5 text-sm font-medium text-accent-text"
          >
            accent-soft chip
          </button>
          <button
            type="button"
            className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-contrast"
          >
            filled accent
          </button>
          <button
            type="button"
            className="rounded-md px-3 py-1.5 text-sm font-medium text-error"
          >
            honest error state
          </button>
        </div>
      </div>

      <div className="glass rounded-xl p-6">
        <h2 className="text-sm font-semibold">Relevance marks</h2>
        <p className="mt-2 text-sm text-ink-muted">
          Snippet highlights are <mark>accent washes</mark> — ink never
          changes color, so AA contrast holds in both themes.
        </p>
        {/* Relevance fingerprint specimen: the bar is decoration-free
            chrome here on purpose; real bars (B2) carry real scores
            from /api/v1 and screen-reader labels. */}
        <div
          className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-edge"
          role="img"
          aria-label="Score bar specimen"
        >
          <div className="h-full w-2/3 rounded-full bg-accent" />
        </div>
        <p className="mt-4 font-mono text-xs text-ink-faint">
          ui-monospace renders scores, tokens and queries — 0123456789
        </p>
      </div>

      <p className="text-center text-xs text-ink-faint">
        No statistics are shown on this page because no index is wired
        up yet — every number in ATLAS comes from a real API response.
      </p>
    </div>
  );
}