import { useEffect, useRef, useState, type RefObject } from "react";
import { SCOPE_TAGS } from "../expression/expressionCatalog";
import { editorText, selectionOffsets } from "./editorSelection";
import { codePoints } from "./linePronunciations";
import { groupHistoryRecords } from "./lineTextLocalHistory";
import { adjustCaret, applyEdits, renameEdits, scopeAround, unwrapEdits, type MarkerEdit } from "./scopeNameEdit";
import type { ScopeNameAnchor, ScopeNameProps } from "./ScopeName";

type Replace = (start: number, end: number, insert: string, caretBefore: number, caretAfter?: number) => void;

/** Keys that move the caret: they bring the tag back after typing hid it. */
const NAVIGATION_KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"]);

type Located = { text: string; caret: number; found: NonNullable<ReturnType<typeof scopeAround>>; anchor: ScopeNameAnchor };

/** The rect of the band's first character (a band that starts at a soft wrap sits on the next line, not where its zero-width marker is); the marker's own rect when the band holds no text. */
function firstCharacterRect(root: HTMLElement, marker: HTMLElement): DOMRect {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  walker.currentNode = marker;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const inside = (node instanceof Element ? node : node.parentElement)?.closest("[data-raw]");
    if (inside === marker) continue;
    if (inside) return marker.getBoundingClientRect();
    if (node.nodeType !== Node.TEXT_NODE || !node.textContent || node.parentElement?.closest("rt")) continue;
    const range = document.createRange();
    range.setStart(node, 0);
    range.setEnd(node, String.fromCodePoint(node.textContent.codePointAt(0)!).length);
    const rect = range.getClientRects?.()[0];
    return rect && rect.height > 0 ? rect : marker.getBoundingClientRect();
  }
  return marker.getBoundingClientRect();
}

/** Where the sticky header ends: a tag whose room above would reach under it goes below instead (the script canvas itself scrolls away, so it is no reference). */
const visibleTop = () => document.querySelector(".app-header")?.getBoundingClientRect().bottom ?? 0;

function locate(root: HTMLElement): Located | null {
  const selected = selectionOffsets(root);
  if (!selected || selected.start !== selected.end) return null;
  const text = editorText(root);
  const caret = codePoints(text).slice(0, selected.end).join("").length;
  const found = scopeAround(text, caret);
  if (!found) return null;
  const marker = root.querySelectorAll<HTMLElement>('.scope-marker[data-side="open"]')[found.index];
  if (!marker || marker.dataset.raw !== `<${found.range.scope}>`) return null;
  const rect = firstCharacterRect(root, marker);
  const bounds = root.getBoundingClientRect();
  return { text, caret, found, anchor: { scope: found.range.scope, left: rect.left, top: rect.top, bottom: rect.bottom, clipTop: visibleTop(), boundLeft: bounds.left, boundRight: bounds.right } };
}

const sameAnchor = (a: ScopeNameAnchor | null, b: ScopeNameAnchor | null) => a === b || (a !== null && b !== null && a.scope === b.scope && a.left === b.left && a.top === b.top && a.bottom === b.bottom && a.clipTop === b.clipTop && a.boundLeft === b.boundLeft && a.boundRight === b.boundRight);

/**
 * The scope name tag of the band the caret is in: its anchor while it should show (null otherwise) and the two edits it offers.
 * Typing hides it; a caret key or a click brings it back. Edits rewrite the raw text through one grouped history step.
 */
export function useScopeName(editor: RefObject<HTMLDivElement | null>, composing: RefObject<boolean>, expressionControl: "emoji" | "tags", renderKey: string, replaceRange: Replace): ScopeNameProps | null {
  const [anchor, setAnchor] = useState<ScopeNameAnchor | null>(null);
  const typing = useRef(false);
  const [blocked, setBlocked] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    const root = editor.current;
    const show = (next: Located | null) => {
      setAnchor((current) => (sameAnchor(current, next?.anchor ?? null) ? current : (next?.anchor ?? null)));
      setBlocked((current) => {
        const names = next ? new Set(SCOPE_TAGS.filter((scope) => renameEdits(next.text, next.found.range, scope) === null)) : new Set<string>();
        return names.size === current.size && [...names].every((name) => current.has(name)) ? current : names;
      });
    };
    const refresh = () => {
      const target = root && expressionControl === "tags" && !typing.current && !composing.current ? locate(root) : null;
      show(target);
    };
    if (!root || expressionControl !== "tags") return;
    const onBeforeInput = () => {
      typing.current = true;
      show(null);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (NAVIGATION_KEYS.has(event.key)) typing.current = false;
    };
    // A caret key or a click that leaves the caret where it was fires no selectionchange, so recompute from the current selection.
    const onKeyUp = (event: KeyboardEvent) => {
      if (NAVIGATION_KEYS.has(event.key)) {
        typing.current = false;
        refresh();
      }
    };
    const onMouseDown = () => {
      typing.current = false;
    };
    const onMouseUp = () => {
      typing.current = false;
      refresh();
    };
    const hide = () => show(null);
    // Only the focused editor follows the selection: listening in every line would re-render all of them on each caret move.
    const follow = () => {
      document.addEventListener("selectionchange", refresh);
      window.addEventListener("scroll", refresh, true);
      window.addEventListener("resize", refresh);
    };
    const unfollow = () => {
      document.removeEventListener("selectionchange", refresh);
      window.removeEventListener("scroll", refresh, true);
      window.removeEventListener("resize", refresh);
    };
    const onFocus = () => {
      unfollow();
      follow();
    };
    const onBlur = () => {
      unfollow();
      hide();
    };
    if (document.activeElement === root) follow();
    root.addEventListener("focus", onFocus);
    root.addEventListener("beforeinput", onBeforeInput);
    root.addEventListener("keydown", onKeyDown);
    root.addEventListener("keyup", onKeyUp);
    root.addEventListener("mouseup", onMouseUp);
    root.addEventListener("mousedown", onMouseDown);
    root.addEventListener("blur", onBlur);
    return () => {
      unfollow();
      root.removeEventListener("focus", onFocus);
      root.removeEventListener("beforeinput", onBeforeInput);
      root.removeEventListener("keydown", onKeyDown);
      root.removeEventListener("keyup", onKeyUp);
      root.removeEventListener("mouseup", onMouseUp);
      root.removeEventListener("mousedown", onMouseDown);
      root.removeEventListener("blur", onBlur);
    };
    // renderKey: the line editor is remounted whenever its text changes, so its listeners follow it.
  }, [editor, composing, expressionControl, renderKey]);
  // While the tag shows, the band's own hover text would cover it: mark the editor so the shared tooltip stays away.
  const active = anchor !== null;
  useEffect(() => {
    const root = editor.current;
    if (!root || !active) return;
    root.setAttribute("data-scope-name-active", "");
    document.dispatchEvent(new Event("scena-hide-tooltip"));
    return () => root.removeAttribute("data-scope-name-active");
  }, [editor, active, renderKey]);
  if (!anchor) return null;
  const apply = (edits: (located: Located) => MarkerEdit[] | null) => {
    const root = editor.current;
    const located = root ? locate(root) : null;
    const planned = located ? edits(located) : null;
    if (!located || !planned) return;
    const toPoint = (units: number) => codePoints(located.text.slice(0, units)).length;
    const caretBefore = toPoint(located.caret);
    const caretAfter = codePoints(applyEdits(located.text, planned).slice(0, adjustCaret(located.caret, planned))).length;
    typing.current = false;
    setAnchor(null);
    // Later markers first, so the earlier offsets stay valid; both changes undo together.
    groupHistoryRecords(() => planned.forEach((edit) => replaceRange(toPoint(edit.start), toPoint(edit.end), edit.insert, caretBefore, caretAfter)));
  };
  return {
    anchor,
    blocked,
    onUnwrap: () => apply((located) => unwrapEdits(located.found.range)),
    onChange: (scope) => apply((located) => renameEdits(located.text, located.found.range, scope)),
  };
}
