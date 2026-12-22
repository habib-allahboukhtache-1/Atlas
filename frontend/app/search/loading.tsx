/**
 * Route-level fallback for /search: a calm placeholder while the server
 * renders. It deliberately does NOT name pipeline stages - which stages
 * run depends on the method, and this file cannot see the URL; the mode
 * links carry the stage hint (ModeSelector) and the real timings arrive
 * with the response (StageStrip). No skeleton flash for cached queries:
 * Next reuses the previous page while prefetching, and this only shows
 * while a genuinely new route render is in flight.
 */
import { WakingUp } from "@/components/WakingUp";

export default function SearchLoading() {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-4 py-6 sm:px-6">
      <div className="glass h-10 rounded-md" />
      <p className="font-mono text-xs text-ink-faint" role="status">
        Searching the index...
      </p>
      {/* Free hosting sleeps: after a few seconds, say why it is slow. */}
      <WakingUp afterSeconds={8} />
      <div className="flex flex-col gap-3" aria-hidden="true">
        {[0, 1, 2].map((row) => (
          <div key={row} className="glass rounded-xl p-4">
            <div className="h-4 w-1/2 rounded bg-edge" />
            <div className="mt-3 h-3 w-full rounded bg-edge" />
            <div className="mt-2 h-3 w-4/5 rounded bg-edge" />
          </div>
        ))}
      </div>
    </div>
  );
}