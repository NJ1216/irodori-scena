type KeptRange = { text: string; start: number; end: number; until: number };

const KEEP_MS = 2_000;
let kept: KeptRange | null = null;

/**
 * Asks for a code-point range to be selected again once the line text has been re-rendered as `text`. The editor is rebuilt (and its caret restored) a moment after
 * an edit, so a selection set right after the edit would be lost: the range is applied by the editor itself after that rebuild, and only for exactly that text.
 */
export function keepRangeSelectedAfterEdit(text: string, start: number, end: number) {
  kept = { text, start, end, until: Date.now() + KEEP_MS };
}

/** Forgets a requested range (the edit it was for was refused or rolled back). */
export function clearKeptRange() {
  kept = null;
}

/** The range requested for this rendered text (consumed once), or null. */
export function takeKeptRange(text: string): { start: number; end: number } | null {
  if (!kept || kept.text !== text) return null;
  const range = kept;
  kept = null;
  return Date.now() > range.until ? null : { start: range.start, end: range.end };
}
