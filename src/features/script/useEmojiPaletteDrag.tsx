import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import { createPortal } from "react-dom";
import { insertIntoLineEditorAtRange, wrapSelectionInLineEditor, type LineTextEditorElement } from "./EmojiTextArea";
import { caretMarkerRect, editorCaretRangeAtPoint } from "./editorSelection";

/** An emoji ghost is a square tile; a palette tag label (Japanese text) is a one-line pill so it never wraps one glyph per line. */
const PICTOGRAPHIC = /\p{Extended_Pictographic}/u;
const START_DISTANCE = 5;
const EDGE_SIZE = 52;
const EDGE_SPEED = 14;

type DropTarget = { editor: LineTextEditorElement; range: Range; rect: DOMRect };
/** What a palette item inserts when dropped: literal text, or a scope pair (an empty pair at the drop point, refused when it would nest the same scope). */
export type DragPayload = { kind: "text"; text: string } | { kind: "scope"; scope: string };
type DragState = { pointerId: number; payload: DragPayload; label: string; startX: number; startY: number; active: boolean };
type GhostState = { label: string; x: number; y: number };

/** A drop on the inline base delivery label lands at raw offset 0 of that line's text. */
function targetOnBaseDelivery(label: Element): DropTarget | null {
  const editor = label.closest(".line-text-editor-wrap")?.querySelector<LineTextEditorElement>(".line-text-editor");
  if (!editor || !editor.closest(".script-canvas")) return null;
  const range = document.createRange();
  range.setStart(editor, 0);
  range.collapse(true);
  const first = document.createRange();
  first.selectNodeContents(editor);
  const box = first.getClientRects()[0];
  const rect = box ? new DOMRect(box.left, box.top, 0, box.height) : caretMarkerRect(editor, range, editor.getBoundingClientRect().left);
  return { editor, range, rect };
}

function targetAtPoint(x: number, y: number): DropTarget | null {
  const hit = document.elementFromPoint(x, y);
  const label = hit?.closest(".base-delivery-label");
  if (label) return targetOnBaseDelivery(label);
  const editor = hit?.closest<LineTextEditorElement>(".script-canvas .line-text-editor");
  if (!editor) return null;
  const range = editorCaretRangeAtPoint(editor, x, y);
  return range ? { editor, range, rect: caretMarkerRect(editor, range, x) } : null;
}

function clearTarget(target: DropTarget | null) {
  target?.editor.classList.remove("is-emoji-drop-target");
}

function dropPayload(destination: DropTarget, payload: DragPayload): "inserted" | "refused" {
  if (payload.kind === "text") {
    insertIntoLineEditorAtRange(destination.editor, payload.text, destination.range);
    return "inserted";
  }
  destination.editor.focus({ preventScroll: true });
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(destination.range);
  return wrapSelectionInLineEditor(destination.editor, payload.scope) === "refused" ? "refused" : "inserted";
}

export function useEmojiPaletteDrag(enabled: boolean, hideTooltip: () => void, onRefused?: () => void) {
  const drag = useRef<DragState | null>(null);
  const target = useRef<DropTarget | null>(null);
  const pointer = useRef({ x: 0, y: 0 });
  const scrollFrame = useRef<number | null>(null);
  const suppressClick = useRef(false);
  const [ghost, setGhost] = useState<GhostState | null>(null);
  const [marker, setMarker] = useState<DOMRect | null>(null);

  const stopScroll = () => {
    if (scrollFrame.current !== null) cancelAnimationFrame(scrollFrame.current);
    scrollFrame.current = null;
  };
  const updateTarget = () => {
    const next = targetAtPoint(pointer.current.x, pointer.current.y);
    if (target.current?.editor !== next?.editor) {
      clearTarget(target.current);
      next?.editor.classList.add("is-emoji-drop-target");
    }
    target.current = next;
    setMarker(next?.rect ?? null);
  };
  const autoScroll = () => {
    const canvas = document.querySelector<HTMLElement>(".script-canvas");
    if (!canvas || !drag.current?.active) return stopScroll();
    const rect = canvas.getBoundingClientRect();
    const inside = pointer.current.x >= rect.left && pointer.current.x <= rect.right && pointer.current.y >= rect.top && pointer.current.y <= rect.bottom;
    const speed = !inside ? 0 : pointer.current.y < rect.top + EDGE_SIZE ? -EDGE_SPEED : pointer.current.y > rect.bottom - EDGE_SIZE ? EDGE_SPEED : 0;
    if (speed) canvas.scrollTop += speed;
    updateTarget();
    scrollFrame.current = requestAnimationFrame(autoScroll);
  };
  const cancel = () => {
    stopScroll();
    clearTarget(target.current);
    target.current = null;
    drag.current = null;
    document.documentElement.classList.remove("is-dragging-expression-emoji");
    setGhost(null);
    setMarker(null);
  };
  const finish = (commit: boolean) => {
    const destination = target.current;
    const current = drag.current;
    const outcome = commit && current?.active && destination ? dropPayload(destination, current.payload) : null;
    cancel();
    if (outcome === "refused") onRefused?.();
  };

  useEffect(() => {
    const keydown = (event: KeyboardEvent) => event.key === "Escape" && finish(false);
    const blur = () => finish(false);
    window.addEventListener("keydown", keydown);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", keydown);
      window.removeEventListener("blur", blur);
      cancel();
    };
    // Gesture callbacks intentionally own their initial refs until unmount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handlersFor = (payload: DragPayload, label: string) => {
    if (!enabled) return {};
    return {
      onPointerDown: (event: ReactPointerEvent<HTMLButtonElement>) => {
        if (event.button !== 0) return;
        suppressClick.current = false;
        drag.current = { pointerId: event.pointerId, payload, label, startX: event.clientX, startY: event.clientY, active: false };
        event.currentTarget.setPointerCapture?.(event.pointerId);
      },
      onPointerMove: (event: ReactPointerEvent<HTMLButtonElement>) => {
        const current = drag.current;
        if (!current || current.pointerId !== event.pointerId) return;
        pointer.current = { x: event.clientX, y: event.clientY };
        if (!current.active && Math.hypot(event.clientX - current.startX, event.clientY - current.startY) < START_DISTANCE) return;
        if (!current.active) {
          current.active = true;
          hideTooltip();
          document.documentElement.classList.add("is-dragging-expression-emoji");
          scrollFrame.current = requestAnimationFrame(autoScroll);
        }
        event.preventDefault();
        setGhost({ label: current.label, x: event.clientX, y: event.clientY });
        updateTarget();
      },
      onPointerUp: (event: ReactPointerEvent<HTMLButtonElement>) => {
        if (drag.current?.pointerId !== event.pointerId) return;
        suppressClick.current = drag.current.active;
        if (drag.current.active) event.preventDefault();
        finish(true);
      },
      onPointerCancel: () => finish(false),
      onClickCapture: (event: ReactMouseEvent<HTMLButtonElement>) => {
        if (!suppressClick.current) return;
        suppressClick.current = false;
        event.preventDefault();
        event.stopPropagation();
      },
    };
  };

  const overlay =
    enabled && (ghost || marker)
      ? createPortal(
          <>
            {ghost && (
              <div className={PICTOGRAPHIC.test(ghost.label) ? "emoji-drag-ghost" : "emoji-drag-ghost is-label"} style={{ left: ghost.x, top: ghost.y }} aria-hidden="true">
                {ghost.label}
              </div>
            )}
            {marker && <div className="emoji-drop-caret" style={{ left: marker.left, top: marker.top, height: marker.height }} aria-hidden="true" />}
          </>,
          document.body,
        )
      : null;
  return { handlersFor, overlay };
}
