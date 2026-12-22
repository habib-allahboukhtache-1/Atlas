"use client";

/**
 * Cold-start hint (Phase 11 addendum): free hosting sleeps.
 *
 * The public demo runs on free tiers that scale to zero (HF Spaces
 * pauses idle Spaces, Neon suspends after 5 idle minutes). The first
 * request after a sleep can take tens of seconds while the API and its
 * models wake. This component says so - but only AFTER `afterSeconds`,
 * so a normal fast search never flashes an excuse for slowness it did
 * not have.
 *
 * It renders nothing on the server and on the first client render
 * (the timer only starts in an effect), so hydration always matches;
 * when it appears it does so inside an `aria-live` region so screen
 * readers hear the explanation too. It never claims to know the real
 * backend state - it is a hint, not a probe.
 */

import { useEffect, useState } from "react";

export function WakingUp({
  afterSeconds = 8,
  message = "Waking the search server - free hosting sleeps when idle, so the first search after a pause can take a while.",
}: {
  afterSeconds?: number;
  message?: string;
}) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (visible) return;
    const timer = setTimeout(() => setVisible(true), afterSeconds * 1000);
    return () => clearTimeout(timer);
    // `visible` is read only to stop re-arming after the hint shows.
  }, [afterSeconds, visible]);

  return (
    <div aria-live="polite">
      {visible ? (
        <p className="font-mono text-xs leading-relaxed text-ink-faint" role="status">
          {message}
        </p>
      ) : null}
    </div>
  );
}
