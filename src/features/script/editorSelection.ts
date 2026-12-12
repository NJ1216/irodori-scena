import { chipRaw, chipRawLength, isChipElement } from "./annotationDom";
import { codePoints } from "./linePronunciations";
import { clamp } from "../shared/number";

type ChipSpan = { chip: HTMLElement; start: number; end: number };

/**
 * One pass over the editor: the raw text, and the raw (code point) range of every chip in it. A chip counts as its raw tag, ruby readings are left out,
 * and block elements and BR become newlines. Offsets come from a running count, so a line with many tags costs one walk, not one clone per tag.
 */
function rawWalk(root: HTMLElement): { text: string; chips: ChipSpan[] } {
  let result = "";
  let points = 0;
  const chips: ChipSpan[] = [];
  const append = (piece: string) => {
    const clean = piece.replace(/\r/g, "");
    result += clean;
    points += codePoints(clean).length;
  };
  const visit = (node: Node) => {
    if (node instanceof HTMLElement && node.tagName === "RT") return;
    if (isChipElement(node)) {
      const start = points;
      append(chipRaw(node));
      chips.push({ chip: node, start, end: points });
      return;
    }
    if (node instanceof HTMLBRElement) {
      append("\n");
      return;
    }
    if (node.nodeType === Node.TEXT_NODE) {
      append(node.textContent ?? "");
      return;
    }
    const block = node instanceof HTMLElement && (node.tagName === "DIV" || node.tagName === "P");
    if (block && result && !result.endsWith("\n")) append("\n");
    node.childNodes.forEach(visit);
    if (block && node.nextSibling && !result.endsWith("\n")) append("\n");
  };
  root.childNodes.forEach(visit);
  return { text: result, chips };
}

export function editorText(root: HTMLElement) {
  return rawWalk(root).text;
}

/** The raw (code point) range of every chip in the editor, in one walk. */
export function chipSpans(root: HTMLElement): { start: number; end: number; raw: string }[] {
  return rawWalk(root).chips.map(({ chip, start, end }) => ({ start, end, raw: chipRaw(chip) }));
}

function pointOffset(root: HTMLElement, node: Node, offset: number) {
  const range = document.createRange();
  range.setStart(root, 0);
  range.setEnd(node, offset);
  const container = document.createElement("div");
  container.append(range.cloneContents());
  return codePoints(editorText(container)).length;
}

type PointCaretDocument = Document & {
  caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node; offset: number } | null;
  caretRangeFromPoint?: (x: number, y: number) => Range | null;
};

function rangeOutsideReading(root: HTMLElement, range: Range, x: number) {
  const element = range.startContainer instanceof Element ? range.startContainer : range.startContainer.parentElement;
  const reading = element?.closest("rt");
  if (!reading || !root.contains(reading)) return range;
  const ruby = reading.closest("ruby");
  if (!ruby) return null;
  const corrected = document.createRange();
  if (x < ruby.getBoundingClientRect().left + ruby.getBoundingClientRect().width / 2) corrected.setStartBefore(ruby);
  else corrected.setStartAfter(ruby);
  corrected.collapse(true);
  return corrected;
}

/** A point inside a chip (a tag is one unit) moves to the chip's nearer edge, so an insertion lands next to it and never splits it. */
function rangeOutsideChip(root: HTMLElement, range: Range, x: number) {
  const element = range.startContainer instanceof Element ? range.startContainer : range.startContainer.parentElement;
  const chip = element?.closest("[data-raw]");
  const parent = chip?.parentNode;
  if (!chip || !parent || !root.contains(chip)) return range;
  const bounds = chip.getBoundingClientRect();
  const index = Array.prototype.indexOf.call(parent.childNodes, chip);
  const corrected = document.createRange();
  corrected.setStart(parent, x < bounds.left + bounds.width / 2 ? index : index + 1);
  corrected.collapse(true);
  return corrected;
}

export function editorCaretRangeAtPoint(root: HTMLElement, x: number, y: number) {
  const pointDocument = document as PointCaretDocument;
  let range: Range | null = null;
  const position = pointDocument.caretPositionFromPoint?.(x, y);
  if (position) {
    range = document.createRange();
    range.setStart(position.offsetNode, position.offset);
    range.collapse(true);
  } else {
    range = pointDocument.caretRangeFromPoint?.(x, y) ?? null;
  }
  if (!range || !root.contains(range.startContainer)) return null;
  const outside = rangeOutsideReading(root, range, x);
  return outside ? rangeOutsideChip(root, outside, x) : outside;
}

export function caretMarkerRect(root: HTMLElement, range: Range, x: number) {
  const rect = range.getBoundingClientRect();
  if (rect.height > 0) return rect;
  const rootRect = root.getBoundingClientRect();
  return new DOMRect(clamp(x, rootRect.left + 6, rootRect.right - 6), rootRect.top + 6, 0, Math.max(20, rootRect.height - 12));
}

export function selectionOffsets(root: HTMLElement) {
  const selection = window.getSelection();
  if (!selection?.rangeCount || !root.contains(selection.anchorNode) || !root.contains(selection.focusNode)) return null;
  const range = selection.getRangeAt(0);
  return {
    start: pointOffset(root, range.startContainer, range.startOffset),
    end: pointOffset(root, range.endContainer, range.endOffset),
    rect: range.getBoundingClientRect(),
  };
}

export function editorCaretOffset(root: HTMLElement) {
  const selection = window.getSelection();
  if (!selection?.rangeCount || !root.contains(selection.focusNode)) return null;
  return pointOffset(root, selection.focusNode!, selection.focusOffset);
}

type DomPoint = { node: Node; offset: number };

/** A chip is atomic: a point before it stays before, a point inside or after it lands after it. */
function chipBoundary(chip: Node, before: boolean): DomPoint {
  const parent = chip.parentNode as Node;
  return { node: parent, offset: Array.prototype.indexOf.call(parent.childNodes, chip) + (before ? 0 : 1) };
}

/** The DOM position of a code-point offset in the visible text (ruby readings excluded, a chip counted as its raw text); boundaries of a ruby resolve to outside it. */
function domPointAtOffset(root: HTMLElement, offset: number): DomPoint | null {
  let remaining = offset;
  let found: DomPoint | null = null;
  const outsideRuby = (node: Node, atStart: boolean): DomPoint | null => {
    const ruby = node.parentElement?.closest("ruby");
    const parent = ruby?.parentNode;
    if (!ruby || !parent) return null;
    return { node: parent, offset: Array.prototype.indexOf.call(parent.childNodes, ruby) + (atStart ? 0 : 1) };
  };
  const visit = (node: Node): boolean => {
    if (node instanceof HTMLElement && node.tagName === "RT") return false;
    if (isChipElement(node) && node.parentNode) {
      const length = chipRawLength(node);
      if (remaining > length) {
        remaining -= length;
        return false;
      }
      found = chipBoundary(node, remaining === 0);
      return true;
    }
    if (node instanceof HTMLBRElement) {
      if (remaining === 0 && node.parentNode) {
        found = { node: node.parentNode, offset: Array.prototype.indexOf.call(node.parentNode.childNodes, node) };
        return true;
      }
      remaining -= 1;
      return false;
    }
    if (node.nodeType === Node.TEXT_NODE) {
      const points = codePoints(node.textContent ?? "");
      if (remaining > points.length) {
        remaining -= points.length;
        return false;
      }
      const edge = remaining === 0 ? outsideRuby(node, true) : remaining === points.length ? outsideRuby(node, false) : null;
      found = edge ?? { node, offset: points.slice(0, remaining).join("").length };
      return true;
    }
    return Array.from(node.childNodes).some(visit);
  };
  const reached = Array.from(root.childNodes).some(visit);
  return reached ? found : { node: root, offset: root.childNodes.length };
}

/** Selects a code-point range of the visible text; returns false when the offsets cannot be mapped. */
export function placeEditorSelection(root: HTMLElement, start: number, end: number = start): boolean {
  const from = domPointAtOffset(root, start);
  const to = start === end ? from : domPointAtOffset(root, end);
  const selection = window.getSelection();
  if (!from || !to || !selection) return false;
  const range = document.createRange();
  range.setStart(from.node, from.offset);
  range.setEnd(to.node, to.offset);
  selection.removeAllRanges();
  selection.addRange(range);
  return true;
}

/** Moves a selection boundary that falls inside a ruby base to the ruby's edge (a caret goes after it), so a wrap never splits a ruby. */
export function widenToRubyBases(root: HTMLElement, start: number, end: number) {
  let s = start;
  let e = end;
  for (const ruby of Array.from(root.querySelectorAll("ruby"))) {
    const parent = ruby.parentNode;
    if (!parent) continue;
    const index = Array.prototype.indexOf.call(parent.childNodes, ruby);
    const from = pointOffset(root, parent, index);
    const to = pointOffset(root, parent, index + 1);
    if (s > from && s < to) s = start === end ? to : from;
    if (e > from && e < to) e = to;
  }
  return { start: s, end: start === end ? s : e };
}

/** The raw text of the current selection inside the editor (chips as their tags), or null when the selection is elsewhere. */
export function selectedEditorText(root: HTMLElement) {
  const selection = window.getSelection();
  if (!selection?.rangeCount || !root.contains(selection.anchorNode) || !root.contains(selection.focusNode)) return null;
  const fragment = selection.getRangeAt(0).cloneContents();
  const container = document.createElement("div");
  container.append(fragment);
  return editorText(container);
}
