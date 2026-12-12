import { parseAnnotations, scopeRanges, type ScopeRange } from "../expression/parseAnnotations";

/** A replacement of text[start:end] (UTF-16 units) by `insert`. */
export type MarkerEdit = { start: number; end: number; insert: string };

const rangesOf = (text: string) => scopeRanges(parseAnnotations(text, "tags"), text.length);
const openMarker = (range: ScopeRange): MarkerEdit => ({ start: range.open, end: range.innerStart, insert: "" });
const closeMarker = (range: ScopeRange): MarkerEdit | null => (range.close === null ? null : { start: range.close, end: range.innerEnd + `</${range.scope}>`.length, insert: "" });

/** The innermost scope whose enclosed text holds the caret (both inner edges count), with its position among the line's opening markers. */
export function scopeAround(text: string, caret: number): { range: ScopeRange; index: number } | null {
  let found: { range: ScopeRange; index: number } | null = null;
  rangesOf(text).forEach((range, index) => {
    if (caret < range.innerStart || caret > range.innerEnd) return;
    if (!found || range.innerStart >= found.range.innerStart) found = { range, index };
  });
  return found;
}

/** The edits that remove a scope's markers (the text between them stays). Later positions first, so they can be applied one after another. */
export function unwrapEdits(range: ScopeRange): MarkerEdit[] {
  const close = closeMarker(range);
  return close ? [close, openMarker(range)] : [openMarker(range)];
}

export function applyEdits(text: string, edits: MarkerEdit[]): string {
  return edits.reduce((current, edit) => current.slice(0, edit.start) + edit.insert + current.slice(edit.end), text);
}

const extentEnd = (range: ScopeRange, length: number) => (range.close === null ? length : range.innerEnd + `</${range.scope}>`.length);

/**
 * The edits that rename a scope's markers, or null when the new name is the same, would pair differently, or would overlap another band of that name
 * (the same effect never nests). Later positions first.
 */
export function renameEdits(text: string, range: ScopeRange, scope: string): MarkerEdit[] | null {
  if (scope === range.scope) return null;
  const edits: MarkerEdit[] = [{ ...openMarker(range), insert: `<${scope}>` }];
  if (range.close !== null) edits.unshift({ ...closeMarker(range)!, insert: `</${scope}>` });
  const next = applyEdits(text, edits);
  const after = rangesOf(next);
  const delta = scope.length - range.scope.length;
  const renamed = after.find((item) => item.scope === scope && item.open === range.open);
  if (!renamed || renamed.close !== (range.close === null ? null : range.close + delta)) return null;
  const start = renamed.open;
  const end = extentEnd(renamed, next.length);
  const collides = after.some((item) => item !== renamed && item.scope === scope && item.open < end && start < extentEnd(item, next.length));
  return collides ? null : edits;
}

/** Where a caret at `caret` ends up after the edits (a caret inside a removed marker lands at its start). */
export function adjustCaret(caret: number, edits: MarkerEdit[]): number {
  return edits.reduce((position, edit) => {
    if (edit.end <= caret) return position + edit.insert.length - (edit.end - edit.start);
    if (edit.start < caret) return position - (caret - edit.start);
    return position;
  }, caret);
}
