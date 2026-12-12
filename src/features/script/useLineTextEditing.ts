import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { LinePronunciation } from "../../types";
import { codePoints, updatePronunciationsForText } from "./linePronunciations";
import { LineTextLocalHistory, type LineTextSnapshot } from "./lineTextLocalHistory";
import { isChipElement, isReadingNode } from "./annotationDom";
import { withoutInvisibleCharacters } from "./chipEditing";
import { editorText, placeEditorSelection, selectionOffsets } from "./editorSelection";
import { takeKeptRange } from "./selectionAfterEdit";

function restoreCaret(root: HTMLElement, point: number) {
  root.focus({ preventScroll: true });
  // Chips count as their raw text and are never entered; the text inside one (its label) is not part of the line.
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
    acceptNode: (node) => {
      if (node.nodeType === Node.TEXT_NODE) return isReadingNode(node) || node.parentElement?.closest("[data-raw]") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
      return isChipElement(node) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
    },
  });
  let remaining = point;
  let node: Node | null;
  while ((node = walker.nextNode())) {
    if (isChipElement(node)) {
      const length = codePoints(node.getAttribute("data-raw") ?? "").length;
      if (remaining > length) {
        remaining -= length;
        continue;
      }
      const range = document.createRange();
      if (remaining === 0) range.setStartBefore(node);
      else range.setStartAfter(node);
      range.collapse(true);
      const selection = window.getSelection();
      selection?.removeAllRanges();
      selection?.addRange(range);
      return;
    }
    const points = codePoints(node.textContent ?? "");
    if (remaining <= points.length) {
      const range = document.createRange();
      range.setStart(node, points.slice(0, remaining).join("").length);
      range.collapse(true);
      const selection = window.getSelection();
      selection?.removeAllRanges();
      selection?.addRange(range);
      return;
    }
    remaining -= points.length;
  }
}

export function useLineTextEditing(value: string, normalized: LinePronunciation[], onChange: (text: string, pronunciations: LinePronunciation[]) => void) {
  const editor = useRef<HTMLDivElement>(null);
  const composing = useRef(false);
  const caret = useRef<number | null>(null);
  const beforeInputCaret = useRef<number | null>(null);
  const snapshot = useMemo<LineTextSnapshot>(() => ({ text: value, pronunciations: normalized }), [normalized, value]);
  const [history] = useState(() => new LineTextLocalHistory(snapshot));
  useLayoutEffect(() => {
    history.sync(snapshot);
    if (caret.current !== null && editor.current) {
      restoreCaret(editor.current, caret.current);
      caret.current = null;
    }
    const kept = editor.current ? takeKeptRange(snapshot.text) : null;
    if (kept && editor.current) placeEditorSelection(editor.current, kept.start, kept.end);
  }, [history, snapshot]);
  const changeLocally = (next: LineTextSnapshot, nextCaret: number | null = null) => {
    history.record(next, beforeInputCaret.current, nextCaret);
    beforeInputCaret.current = nextCaret;
    onChange(next.text, next.pronunciations);
  };
  const restoreLocalHistory = (direction: "undo" | "redo") => {
    const restored = direction === "undo" ? history.undo() : history.redo();
    if (!restored) return;
    caret.current = restored.caret;
    beforeInputCaret.current = restored.caret;
    onChange(restored.text, restored.pronunciations);
  };
  const input = () => {
    const root = editor.current;
    if (!root || composing.current) return;
    const selected = selectionOffsets(root);
    const raw = editorText(root);
    const next = withoutInvisibleCharacters(raw);
    // Text the browser inserted itself (a drop, a replacement) may carry zero-width characters: they never stay, and the caret moves back by those before it.
    const caretAt = selected ? codePoints(withoutInvisibleCharacters(codePoints(raw).slice(0, selected.end).join(""))).length : null;
    caret.current = caretAt;
    // Compare with the newest recorded text, not the props: a grouped edit (a scope wrap) inputs twice before React re-renders.
    const previous = history.latest();
    changeLocally({ text: next, pronunciations: updatePronunciationsForText(previous.text, next, previous.pronunciations) }, caretAt);
  };
  /** Replaces a raw range as one history step (a chip removed with Backspace, a selection over a chip overwritten) and puts the caret after the inserted text. */
  const replaceRange = (start: number, end: number, insert: string, caretBefore: number, caretAfter?: number) => {
    const previous = history.latest();
    const points = codePoints(previous.text);
    const next = [...points.slice(0, start), insert, ...points.slice(end)].join("");
    const after = caretAfter ?? start + codePoints(insert).length;
    caret.current = after;
    beforeInputCaret.current = caretBefore;
    changeLocally({ text: next, pronunciations: updatePronunciationsForText(previous.text, next, previous.pronunciations) }, after);
  };
  const deleteRange = (start: number, end: number, caretBefore: number) => replaceRange(start, end, "", caretBefore);
  return {
    editor,
    deleteRange,
    replaceRange,
    /** Marks a composition as over without reading the DOM (it ended through a raw edit, or focus left mid-composition). */
    endComposition: () => {
      composing.current = false;
    },
    composing,
    changeLocally,
    restoreLocalHistory,
    input,
    onCompositionStart: () => {
      composing.current = true;
      beforeInputCaret.current = editor.current ? (selectionOffsets(editor.current)?.end ?? null) : null;
    },
    onCompositionEnd: () => {
      composing.current = false;
      input();
    },
    onBeforeInput: (root: HTMLElement) => {
      beforeInputCaret.current = selectionOffsets(root)?.end ?? null;
    },
  };
}
