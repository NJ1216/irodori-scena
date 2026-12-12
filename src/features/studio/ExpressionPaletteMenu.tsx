import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ExpressionTagPalette } from "../expression/ExpressionTagPalette";
import type { ExpressionEntry } from "../expression/expressionCatalog";
import { EXPRESSION_TEXTS } from "../expression/expressionTexts";
import { isInsideVariantBubble } from "../expression/useVariantBubble";
import { EmojiPalette } from "../script/EmojiPalette";
import { listenForExpressionPaletteToggle } from "../script/expressionPaletteEvents";
import { PinIcon } from "../shared/PinIcon";
import { Toast } from "../shared/Toast";
import { useModelCapabilities } from "../shared/useModelCapabilities";

type VisibilityOverride = "open" | "closed" | null;
export type ExpressionInsertResult = "inserted" | "refused" | "none";

const REFUSAL_TOAST_MS = 3_000;
const isEditor = (node: EventTarget | null): node is HTMLElement => node instanceof HTMLElement && node.classList.contains("line-text-editor");

export function ExpressionPaletteMenu({ onInsertEmoji, onInsertExpression }: { onInsertEmoji: (emoji: string) => void; onInsertExpression: (entry: ExpressionEntry) => ExpressionInsertResult }) {
  const [pinned, setPinned] = useState(false);
  const [visibility, setVisibility] = useState<VisibilityOverride>(null);
  const [pointerInside, setPointerInside] = useState(false);
  const [focusWithin, setFocusWithin] = useState(false);
  const [refused, setRefused] = useState(false);
  const { expressionControl } = useModelCapabilities();
  const editorSelection = useRef<Range | null>(null);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!refused) return;
    const timer = window.setTimeout(() => setRefused(false), REFUSAL_TOAST_MS);
    return () => window.clearTimeout(timer);
  }, [refused]);

  /** Moving focus into the palette (search field, or a chip by keyboard) takes it from the line editor; track the editor's caret so it can be put back before inserting. */
  useEffect(() => {
    const remember = () => {
      const selection = window.getSelection();
      const range = selection?.rangeCount ? selection.getRangeAt(0) : null;
      const container = range && (range.startContainer instanceof Element ? range.startContainer : range.startContainer.parentElement);
      if (range && container?.closest(".line-text-editor")) editorSelection.current = range.cloneRange();
    };
    // Focus that lands on neither a line editor nor the palette (the stage-direction field, say) invalidates the remembered caret.
    const forgetOnForeignFocus = (event: FocusEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target?.closest(".line-text-editor") && !root.current?.contains(target) && !isInsideVariantBubble(target)) editorSelection.current = null;
    };
    document.addEventListener("selectionchange", remember);
    document.addEventListener("focusin", forgetOnForeignFocus);
    return () => {
      document.removeEventListener("selectionchange", remember);
      document.removeEventListener("focusin", forgetOnForeignFocus);
    };
  }, []);
  function restoreEditorSelection() {
    const range = editorSelection.current;
    if (isEditor(document.activeElement) || !range?.startContainer.isConnected) return;
    const container = range.startContainer instanceof Element ? range.startContainer : range.startContainer.parentElement;
    const editor = container?.closest<HTMLElement>(".line-text-editor");
    if (!editor) return;
    editor.focus({ preventScroll: true });
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
  }
  function insertExpression(entry: ExpressionEntry) {
    restoreEditorSelection();
    if (onInsertExpression(entry) === "refused") setRefused(true);
  }

  useEffect(
    () =>
      listenForExpressionPaletteToggle(() => {
        if (document.documentElement.classList.contains("is-dragging-expression-emoji")) return;
        setVisibility((current) => {
          if (current === "open") return "closed";
          if (current === "closed") return "open";
          return pinned || pointerInside || focusWithin ? "closed" : "open";
        });
      }),
    [focusWithin, pinned, pointerInside],
  );

  const pinButton = (
    <button
      type="button"
      className="main-window-submenu-pin"
      aria-label={pinned ? "表情パレットのピン留めを解除" : "表情パレットをピン留め"}
      aria-pressed={pinned}
      title={pinned ? "ピン留めを解除" : "表示をピン留め"}
      onClick={() => {
        setVisibility(null);
        setPinned((current) => !current);
      }}
    >
      <PinIcon />
    </button>
  );

  return (
    <div
      ref={root}
      className={`main-window-footer-item main-window-expression-menu${pinned ? " is-pinned" : ""}${pointerInside || focusWithin ? " is-engaged" : ""}${visibility ? ` is-keyboard-${visibility}` : ""}`}
      onMouseDown={(event) => {
        if (!(event.target instanceof HTMLInputElement)) event.preventDefault();
      }}
      onMouseEnter={() => {
        setVisibility(null);
        setPointerInside(true);
      }}
      onMouseLeave={() => setPointerInside(false)}
      onFocusCapture={() => {
        setVisibility(null);
        setFocusWithin(true);
      }}
      onBlurCapture={(event) => {
        // The variant bubble is a portal outside this element, but focus inside it is still focus inside the palette.
        if (!event.currentTarget.contains(event.relatedTarget) && !isInsideVariantBubble(event.relatedTarget)) setFocusWithin(false);
      }}
    >
      <button type="button" aria-label="表情パレット" aria-pressed={pinned}>
        <span aria-hidden="true">☺</span>
        <span>表情パレット</span>
      </button>
      <section className="main-window-footer-submenu main-window-expression-submenu" aria-label="表情パレットメニュー" data-expression-control={expressionControl}>
        {expressionControl === "tags" ? (
          <ExpressionTagPalette onInsert={insertExpression} onRefused={() => setRefused(true)} headerAction={pinButton} dragToScript />
        ) : (
          <>
            <header>
              <strong>表情パレット</strong>
              {pinButton}
            </header>
            <EmojiPalette onInsert={onInsertEmoji} dragToScript />
          </>
        )}
      </section>
      {refused && createPortal(<Toast title={EXPRESSION_TEXTS.refusal} />, document.body)}
    </div>
  );
}
