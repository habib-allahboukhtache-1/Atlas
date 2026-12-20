import type { ReactNode } from "react";
import type { HighlightRange } from "@/lib/api";

/**
 * Renders plain text with exact character ranges wrapped in <mark>
 * (the API emits plain text + ranges, never markup - task A4).
 * Ranges are clamped to the text and merged defensively: overlapping
 * or out-of-bounds ranges degrade to fewer highlights, never to
 * garbled output or a crash.
 */
export function HighlightedText({
  text,
  ranges,
}: {
  text: string;
  ranges: HighlightRange[];
}) {
  const clean = ranges
    .map((range) => ({
      start: Math.max(0, Math.min(range.start, text.length)),
      end: Math.max(0, Math.min(range.end, text.length)),
    }))
    .filter((range) => range.end > range.start)
    .sort((a, b) => a.start - b.start);

  const merged: HighlightRange[] = [];
  for (const range of clean) {
    const last = merged[merged.length - 1];
    if (last && range.start <= last.end) {
      last.end = Math.max(last.end, range.end);
    } else {
      merged.push({ ...range });
    }
  }

  const nodes: ReactNode[] = [];
  let cursor = 0;
  merged.forEach((range, index) => {
    if (range.start > cursor) nodes.push(text.slice(cursor, range.start));
    nodes.push(<mark key={index}>{text.slice(range.start, range.end)}</mark>);
    cursor = range.end;
  });
  if (cursor < text.length) nodes.push(text.slice(cursor));

  return <>{nodes}</>;
}