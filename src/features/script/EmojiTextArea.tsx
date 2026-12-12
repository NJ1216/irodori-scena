import { useMemo, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { LinePronunciation } from "../../types";
import { useModelCapabilities } from "../shared/useModelCapabilities";
import { AnnotatedText } from "./AnnotatedText";
import { codePoints, normalizeLinePronunciations } from "./linePronunciations";
import { tagAlreadyAt, wrapScope } from "../expression/expressionInsert";
import { editorText, placeEditorSelection, selectedEditorText, selectionOffsets, widenToRubyBases } from "./editorSelection";
import { clearKeptRange, keepRangeSelectedAfterEdit } from "./selectionAfterEdit";
import { groupHistoryRecords } from "./lineTextLocalHistory";
import { handleLineEditorKey } from "./lineEditorKeys";
import { useChipEditing } from "./useChipEditing";
import { useEmojiHover } from "./useEmojiHover";
import { useLineTextEditing } from "./useLineTextEditing";
import { ScopeName } from "./ScopeName";
import { useScopeName } from "./useScopeName";
import { useRubyEditing, type EditorSelection, type RubyPopoverState } from "./useRubyEditing";

export type LineTextEditorElement = HTMLDivElement;

function revealSelectionAtPointer(root: HTMLElement, value: string, clientX: number, clientY: number, show: (selection: EditorSelection) => void) {
  const selected = selectionOffsets(root);
  if (!selected || selected.start === selected.end) return;
  const { left, right, top, bottom } = selected.rect;
  if (clientX < left || clientX > right || clientY < top || clientY > bottom + 10) return;
  show({ ...selected, text: codePoints(value).slice(selected.start, selected.end).join("") });
}

function RubyPopover({ popover, reading, onReading, onSave, onClose, onDelete }: { popover: RubyPopoverState; reading: string; onReading: (value: string) => void; onSave: () => void; onClose: () => void; onDelete: () => void }) {
  return createPortal(
    <div className="ruby-popover" style={{ left: popover.x, top: popover.y }} onMouseDown={(event) => event.preventDefault()}>
      <input
        aria-label="読み"
        placeholder="読み"
        autoFocus
        value={reading}
        onChange={(event) => onReading(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            onSave();
          }
          if (event.key === "Escape") onClose();
        }}
      />
      {popover.item && (
        <button className="ruby-delete" type="button" aria-label="ルビを削除" onClick={onDelete}>
          <svg className="trash-icon" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M4 7h16M10 11v6m4-6v6M9 7l1-2h4l1 2m-9 0 1 13h10l1-13" />
          </svg>
        </button>
      )}
    </div>,
    document.body,
  );
}

export function EmojiTextArea({
  value,
  pronunciations = [],
  onChange,
  onCommit,
  onTextFocus,
  onNotice,
  lead,
}: {
  value: string;
  pronunciations?: LinePronunciation[];
  onChange: (text: string, pronunciations: LinePronunciation[]) => void;
  onCommit: () => void;
  onTextFocus: (element: LineTextEditorElement) => void;
  onNotice?: (message: string) => void;
  /** Drawn inline before the first character but outside the editable element, so it never enters the raw-text mapping. */
  lead?: ReactNode;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const normalized = useMemo(() => normalizeLinePronunciations(value, pronunciations), [pronunciations, value]);
  const { expressionControl } = useModelCapabilities();
  const { editor, composing, endComposition, deleteRange, replaceRange, changeLocally, restoreLocalHistory, input, onCompositionStart, onCompositionEnd, onBeforeInput } = useLineTextEditing(value, normalized, onChange);
  const ruby = useRubyEditing({ value, normalized, editor, wrap, composing, changeLocally, onCommit, onNotice });
  const emoji = useEmojiHover();
  const renderKey = expressionControl + ":" + value + "\\u0000" + normalized.map((item) => item.id + ":" + item.start + ":" + item.end + ":" + item.reading).join("|");
  const chipEditing = useChipEditing(editor, composing, replaceRange);
  const scopeName = useScopeName(editor, composing, expressionControl, renderKey, replaceRange);
  const keyActions = { composing, deleteRange, restoreLocalHistory, ruby };
  return (
    <div ref={wrap} className="line-text-editor-wrap">
      {lead}
      <div
        key={renderKey}
        ref={editor}
        className="line-text-editor"
        contentEditable
        suppressContentEditableWarning
        role="textbox"
        aria-multiline="true"
        data-placeholder="台詞を入力…"
        onFocus={(event) => onTextFocus(event.currentTarget)}
        onMouseDown={endComposition}
        onMouseUp={ruby.rememberSelection}
        onKeyUp={(event) => {
          if (event.shiftKey) ruby.rememberSelection();
        }}
        onKeyDown={(event) => handleLineEditorKey(event, keyActions)}
        onMouseMove={(event) => {
          emoji.showEmojiAtPointer(event);
          revealSelectionAtPointer(event.currentTarget, value, event.clientX, event.clientY, ruby.showPointerSelection);
        }}
        onMouseLeave={emoji.hideEmoji}
        onCompositionStart={onCompositionStart}
        onCompositionEnd={(event) => {
          if (chipEditing.finishComposition(event.data)) endComposition();
          else onCompositionEnd();
        }}
        onInput={input}
        onBeforeInput={(event) => onBeforeInput(event.currentTarget)}
        onBlur={() => {
          endComposition();
          if (!ruby.popover) onCommit();
        }}
        onCopy={(event) => {
          const selected = selectedEditorText(event.currentTarget);
          if (selected !== null) {
            event.preventDefault();
            event.clipboardData.setData("text/plain", selected);
          }
        }}
        onCut={chipEditing.onCut}
        onPaste={chipEditing.onPaste}
      >
        <AnnotatedText text={value} values={normalized} expressionControl={expressionControl} onEditRuby={ruby.edit} />
      </div>
      {ruby.selection &&
        ruby.showSelectionAction &&
        createPortal(
          <div className="ruby-selection-action" style={{ left: ruby.selection.rect.left + ruby.selection.rect.width / 2, top: ruby.selection.rect.bottom + 6 }} onMouseDown={(event) => event.preventDefault()}>
            <button type="button" onClick={ruby.openSelection}>
              読みを設定
            </button>
          </div>,
          document.body,
        )}
      {ruby.popover && <RubyPopover popover={ruby.popover} reading={ruby.reading} onReading={ruby.setReading} onSave={ruby.save} onClose={() => ruby.setPopover(null)} onDelete={ruby.remove} />}
      {scopeName && <ScopeName {...scopeName} />}
      {emoji.emojiTooltip}
    </div>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function insertIntoLineEditor(element: LineTextEditorElement, text: string) {
  element.focus();
  // A caret inside a ruby word moves to the word's end first: inserting inside the base would drop the reading.
  const selected = selectionOffsets(element);
  if (selected && selected.start === selected.end) {
    const widened = widenToRubyBases(element, selected.start, selected.end);
    if (widened.start !== selected.start) placeEditorSelection(element, widened.start);
  }
  document.execCommand("insertText", false, text);
}

// eslint-disable-next-line react-refresh/only-export-components
export function insertIntoLineEditorAtRange(element: LineTextEditorElement, text: string, range: Range) {
  element.focus({ preventScroll: true });
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
  document.execCommand("insertText", false, text);
}

/** The editor remounts when its text changes, so after an edit the live element is the focused one. */
function liveLineEditor(element: LineTextEditorElement): LineTextEditorElement {
  if (element.isConnected) return element;
  const active = document.activeElement;
  return (active instanceof HTMLElement ? active.closest<LineTextEditorElement>(".line-text-editor") : null) ?? element;
}

/**
 * Wraps the current selection (or a caret) in <scope>…</scope> by two insertions, so ruby readings inside the selection survive.
 * Both insertions are one undo step. The selection widens to whole ruby bases. Returns "refused" and leaves the text untouched when the same scope
 * would be nested or when the edit cannot be completed (a half-done wrap is rolled back).
 */
// eslint-disable-next-line react-refresh/only-export-components
export function wrapSelectionInLineEditor(element: LineTextEditorElement, scope: string): "wrapped" | "refused" {
  const open = `<${scope}>`;
  const close = `</${scope}>`;
  const text = editorText(element);
  const points = codePoints(text);
  const selected = selectionOffsets(element) ?? { start: points.length, end: points.length };
  const { start, end } = widenToRubyBases(element, selected.start, selected.end);
  const toUnits = (offset: number) => points.slice(0, offset).join("").length;
  const result = wrapScope(text, toUnits(start), toUnits(end), scope);
  if ("refused" in result) return "refused";
  const startPoint = codePoints(text.slice(0, result.selStart - open.length)).length;
  const endPoint = codePoints(text.slice(0, result.selEnd - open.length)).length;
  element.focus({ preventScroll: true });
  // Keep the wrapped text selected (after the editor is rebuilt) so the next palette tag applies to the same range; asked for only once the wrap can no longer be refused.
  const keepRange = () => {
    if (endPoint > startPoint) keepRangeSelectedAfterEdit(result.text, startPoint + codePoints(open).length, endPoint + codePoints(open).length);
  };
  return groupHistoryRecords(() => {
    if (!placeEditorSelection(element, endPoint)) return "refused";
    document.execCommand("insertText", false, close);
    const editor = liveLineEditor(element);
    if (placeEditorSelection(editor, startPoint)) {
      keepRange();
      document.execCommand("insertText", false, open);
      return "wrapped";
    }
    clearKeptRange();
    // Roll back the closing tag so no orphan is left behind.
    const closeLength = codePoints(close).length;
    if (placeEditorSelection(editor, endPoint, endPoint + closeLength)) document.execCommand("delete");
    return "refused";
  });
}

/**
 * Inserts a square-bracket tag from the palette. With a caret it goes in at the caret. With a selected range it goes in at the start of the range and the same
 * text stays selected after it (the selection is never replaced), so several tags can be applied to one range in a row. A tag already in the run of tags at that
 * position is not added again: "duplicate" is returned and nothing, selection included, is touched.
 */
// eslint-disable-next-line react-refresh/only-export-components
export function insertTagInLineEditor(element: LineTextEditorElement, tagText: string): "inserted" | "duplicate" | "refused" {
  const text = editorText(element);
  const points = codePoints(text);
  const selected = selectionOffsets(element) ?? { start: points.length, end: points.length };
  // A start inside a ruby word moves to the word's edge (before it for a range, after it for a caret), so the reading survives.
  const { start } = widenToRubyBases(element, selected.start, selected.end);
  const end = selected.start === selected.end ? start : selected.end;
  const at = points.slice(0, start).join("").length;
  if (tagAlreadyAt(text, at, tagText)) return "duplicate";
  const length = codePoints(tagText).length;
  element.focus({ preventScroll: true });
  if (!placeEditorSelection(element, start)) return "refused";
  if (start !== end) keepRangeSelectedAfterEdit(text.slice(0, at) + tagText + text.slice(at), start + length, end + length);
  document.execCommand("insertText", false, tagText);
  return "inserted";
}
