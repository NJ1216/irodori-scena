import { chipRanges, singleTagRange } from "./chipEditing";
import { selectionOffsets } from "./editorSelection";

export type ChipDeletion = { start: number; end: number; caret: number };

/** The raw range a collapsed Backspace (chip ends at the caret) or Delete (chip starts at the caret) must remove as one unit, or null to leave the key to the browser. */
export function chipDeletionRange(root: HTMLElement, key: "Backspace" | "Delete"): ChipDeletion | null {
  const selected = selectionOffsets(root);
  if (!selected || selected.start !== selected.end) return null;
  const caret = selected.end;
  const chip = chipRanges(root).find((range) => (key === "Backspace" ? range.end === caret : range.start === caret));
  return chip ? { ...singleTagRange(chip, key === "Backspace"), caret } : null;
}
