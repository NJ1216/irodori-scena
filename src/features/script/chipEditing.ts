import { chipSpans, editorText, selectionOffsets } from "./editorSelection";
import { codePoints } from "./linePronunciations";

export type RawEdit = { start: number; end: number; insert: string; caretBefore: number };
type Range = { start: number; end: number };
type ChipRange = Range & { raw: string };

const BACKWARD = new Set(["deleteContentBackward", "deleteWordBackward", "deleteSoftLineBackward", "deleteHardLineBackward"]);
const FORWARD = new Set(["deleteContentForward", "deleteWordForward", "deleteSoftLineForward", "deleteHardLineForward"]);
const SELECTION_DELETE = new Set(["deleteByCut", "deleteContent"]);
const INSERT = new Set(["insertText", "insertReplacementText", "insertFromPaste", "insertFromDrop"]);
const LINE_BREAK = "insertLineBreak";
/** Zero-width, bidi-control and soft-hyphen characters plus C0/C1 controls (tab and newlines stay); the emoji joiner U+200D stays. Mirrors the server's `strip_invisible_characters`. */
const INVISIBLE = /[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/g;

/** The scope markers in the preview and editor carry a zero-width space, so copied text can hold them; it is never stored. */
export const withoutInvisibleCharacters = (text: string) => text.replace(INVISIBLE, "");

/** The raw (code point) range of every chip in the editor. */
export const chipRanges = (root: HTMLElement): ChipRange[] => chipSpans(root);

/**
 * What one Backspace (backward) or Delete removes from a chip: the whole chip, except that a collapsed chain of three or more tags is one chip on screen
 * but is taken apart one tag per key press: the last tag for Backspace, the first for Delete.
 */
export function singleTagRange(chip: ChipRange, backward: boolean): Range {
  const tags = chip.raw.match(/\[[^\]]*\]/g);
  if (!tags || tags.length < 3 || tags.join("") !== chip.raw) return { start: chip.start, end: chip.end };
  const length = codePoints(backward ? tags[tags.length - 1] : tags[0]).length;
  return backward ? { start: chip.end - length, end: chip.end } : { start: chip.start, end: chip.start + length };
}

function unitLength(text: string, backward: boolean, granularity: "grapheme" | "word"): number {
  if (!text) return 0;
  const segments = Array.from(new Intl.Segmenter("ja", { granularity }).segment(text));
  const pieces = backward ? segments.reverse() : segments;
  let length = 0;
  for (const piece of pieces) {
    length += codePoints(piece.segment).length;
    if (granularity === "grapheme" || piece.isWordLike) break;
  }
  return length;
}

function collapsedRange(type: string, points: string[], caret: number): Range {
  const backward = BACKWARD.has(type);
  const line = type.includes("Line");
  const text = backward ? points.slice(0, caret).join("") : points.slice(caret).join("");
  if (line) {
    const newline = backward ? text.lastIndexOf("\n") : text.indexOf("\n");
    const kept = backward ? codePoints(text.slice(0, newline + 1)).length : codePoints(text.slice(0, newline < 0 ? text.length : newline)).length;
    return backward ? { start: kept, end: caret } : { start: caret, end: caret + kept };
  }
  const length = unitLength(text, backward, type.includes("Word") ? "word" : "grapheme");
  return backward ? { start: caret - length, end: caret } : { start: caret, end: caret + length };
}

type Selected = { start: number; end: number };

/** The raw range an input event asks to replace, or null when it is not a deletion or overwrite this module handles. */
function requestedRange(inputType: string, selected: Selected, points: string[], inserted: string | null): Range | null {
  const collapsed = selected.start === selected.end;
  const whole = { start: selected.start, end: selected.end };
  if (inputType === LINE_BREAK) return whole;
  if (INSERT.has(inputType)) return collapsed || inserted === null ? null : whole;
  if (SELECTION_DELETE.has(inputType)) return collapsed ? null : whole;
  if (BACKWARD.has(inputType) || FORWARD.has(inputType)) return collapsed ? collapsedRange(inputType, points, selected.end) : whole;
  return null;
}

/** A collapsed Backspace or Delete next to a collapsed chain removes one tag of it, not the whole chain. */
function collapsedChainTag(chips: ChipRange[], inputType: string, caret: number): Range | null {
  const backward = BACKWARD.has(inputType);
  if (!(backward || FORWARD.has(inputType)) || inputType.includes("Line")) return null;
  const chip = chips.find((item) => (backward ? item.end === caret : item.start === caret));
  if (!chip) return null;
  const part = singleTagRange(chip, backward);
  return part.start === chip.start && part.end === chip.end ? null : part;
}

/**
 * The raw-text change a deletion or an overwrite stands for, when it touches a chip; null leaves the event to the browser.
 * Chrome writes a newline placeholder into a line whose first or only content becomes a non-editable chip, so those edits are applied to the raw text instead.
 */
export function chipAwareEdit(root: HTMLElement, inputType: string, inserted: string | null): RawEdit | null {
  // Typing a character at a caret is the common case and never touches a chip: leave it to the browser without measuring anything.
  if (INSERT.has(inputType) && window.getSelection()?.isCollapsed !== false) return null;
  const chips = chipRanges(root);
  const selected = chips.length > 0 ? selectionOffsets(root) : null;
  if (!selected) return null;
  const range = requestedRange(inputType, selected, codePoints(editorText(root)), inserted);
  if (!range || (range.start === range.end && inputType !== LINE_BREAK)) return null;
  const single = selected.start === selected.end ? collapsedChainTag(chips, inputType, selected.end) : null;
  if (single) return { ...single, insert: "", caretBefore: selected.end };
  const touching = chips.filter((chip) => chip.start <= range.end && chip.end >= range.start);
  if (touching.length === 0) return null;
  const overlapping = touching.filter((chip) => chip.start < range.end && chip.end > range.start);
  const start = Math.min(range.start, ...overlapping.map((chip) => chip.start));
  const end = Math.max(range.end, ...overlapping.map((chip) => chip.end));
  const insert = inputType === LINE_BREAK ? "\n" : INSERT.has(inputType) ? withoutInvisibleCharacters(inserted ?? "").replace(/\r\n?/g, "\n") : "";
  return { start, end, insert, caretBefore: selected.end };
}
