import { useEffect, useRef, type ClipboardEvent as ReactClipboardEvent, type RefObject } from "react";
import { chipAwareEdit, chipRanges, withoutInvisibleCharacters } from "./chipEditing";
import { selectedEditorText, selectionOffsets } from "./editorSelection";

type Replace = (start: number, end: number, insert: string, caretBefore: number) => void;

/**
 * Deletions and overwrites that touch a chip are applied to the raw text, not by the browser: a contenteditable=false chip that becomes the first or only content
 * makes Chrome write a newline placeholder into the line, which would end up in the stored text.
 */
export function useChipEditing(editor: RefObject<HTMLDivElement | null>, composing: RefObject<boolean>, replaceRange: Replace) {
  /** The raw range an IME composition replaces when that range touches a chip; the browser composes at a collapsed caret and the range is applied once, at the end. */
  const replaced = useRef<{ start: number; end: number; caretBefore: number } | null>(null);
  useEffect(() => {
    const root = editor.current;
    if (!root) return;
    const onBeforeInput = (event: Event) => {
      const input = event as InputEvent;
      if (composing.current || input.isComposing) return;
      const inserted = input.data ?? input.dataTransfer?.getData("text/plain") ?? null;
      const change = chipAwareEdit(root, input.inputType, inserted);
      if (!change) return;
      input.preventDefault();
      replaceRange(change.start, change.end, change.insert, change.caretBefore);
    };
    const onCompositionStart = () => {
      replaced.current = null;
      const change = chipAwareEdit(root, "deleteContent", null);
      const selection = window.getSelection();
      if (!change || !selection?.rangeCount) return;
      replaced.current = { start: change.start, end: change.end, caretBefore: change.caretBefore };
      selection.getRangeAt(0).deleteContents();
    };
    root.addEventListener("beforeinput", onBeforeInput);
    root.addEventListener("compositionstart", onCompositionStart);
    return () => {
      root.removeEventListener("beforeinput", onBeforeInput);
      root.removeEventListener("compositionstart", onCompositionStart);
    };
  });
  return {
    /** Ends a composition that replaced a range touching a chip: the committed text goes into the raw text in one change. False when the composition did not touch a chip. */
    finishComposition(committed: string) {
      const change = replaced.current;
      replaced.current = null;
      if (!change) return false;
      replaceRange(change.start, change.end, committed.replace(/\r\n?/g, "\n"), change.caretBefore);
      return true;
    },
    /** Paste is plain text. The browser writes it without a beforeinput event, so a paste that overwrites a selection touching a chip is applied to the raw text here, as one history step. */
    onPaste(event: ReactClipboardEvent<HTMLDivElement>) {
      event.preventDefault();
      const text = withoutInvisibleCharacters(event.clipboardData.getData("text/plain"));
      const change = chipAwareEdit(event.currentTarget, "insertFromPaste", text);
      if (change) replaceRange(change.start, change.end, change.insert, change.caretBefore);
      else document.execCommand("insertText", false, text);
    },
    /** Cut puts the raw tags on the clipboard (the browser would copy the chip labels) and removes the range from the raw text. */
    onCut(event: ReactClipboardEvent<HTMLDivElement>) {
      const root = event.currentTarget;
      const selected = selectionOffsets(root);
      const text = selectedEditorText(root);
      if (!selected || selected.start === selected.end || text === null || chipRanges(root).length === 0) return;
      event.preventDefault();
      event.clipboardData.setData("text/plain", text);
      replaceRange(selected.start, selected.end, "", selected.end);
    },
  };
}
