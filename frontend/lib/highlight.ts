/**
 * Presentation-only term highlighting for the document page (B3).
 *
 * The results-page snippets carry exact API ranges; a full document
 * body has no ranges, so we match whole words against the searched
 * terms. Terms are index stems (e.g. "telescop"), body words are
 * surface forms ("telescope"), so matching is word-aware: equal,
 * prefix either way, or a long shared stem prefix. This is a
 * reading aid, not evidence - the count shown in the UI is the
 * count of words this function actually marked.
 */

export interface TextRange {
  start: number;
  end: number;
}

/** Extract searchable terms from an effective query string. */
export function extractQueryTerms(effective: string): string[] {
  const terms = new Set<string>();
  for (const raw of effective.split(/[\s()"]+/)) {
    const cleaned = raw.replace(/~$/, "").split(":").pop() ?? "";
    if (cleaned && cleaned.toUpperCase() !== "AND" &&
        cleaned.toUpperCase() !== "OR" &&
        cleaned.toUpperCase() !== "NOT") {
      terms.add(cleaned.toLowerCase());
    }
  }
  return [...terms];
}

function commonPrefixLength(a: string, b: string): number {
  const limit = Math.min(a.length, b.length);
  let index = 0;
  while (index < limit && a[index] === b[index]) index++;
  return index;
}

function wordMatchesTerm(word: string, term: string): boolean {
  if (word === term) return true;
  if (word.startsWith(term) || (term.startsWith(word) && word.length >= 4)) {
    return true;
  }
  // Stem drift: "observatori" (stem) vs "observatory" (surface) share
  // a long prefix but neither contains the other.
  const shared = commonPrefixLength(word, term);
  return shared >= 7 && shared >= 0.7 * Math.min(word.length, term.length);
}

/** Whole-word ranges in `text` matching any term, in text order. */
export function highlightRangesForTerms(
  text: string,
  terms: string[],
): TextRange[] {
  if (terms.length === 0) return [];
  const ranges: TextRange[] = [];
  const wordPattern = /[\p{L}\p{N}_']+/gu;
  let match: RegExpExecArray | null;
  while ((match = wordPattern.exec(text)) !== null) {
    const word = match[0].toLowerCase();
    if (terms.some((term) => wordMatchesTerm(word, term))) {
      ranges.push({ start: match.index, end: match.index + match[0].length });
    }
  }
  return ranges;
}