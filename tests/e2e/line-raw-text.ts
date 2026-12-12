import { expect, type Locator, type Page } from "@playwright/test";
import { installMockApi } from "./mock-api";

/** The first line's text editor. */
export const editor = (page: Page) => page.locator(".line-text-editor").first();

/** Opens the app with a v5 model and types `text` as the whole text of line 1. */
export async function startWithText(page: Page, text: string) {
  await installMockApi(page, { v5Tts: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await editor(page).click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type(text);
  await expect.poll(() => rawLineText(editor(page))).toBe(text);
}

/** Collects every saved text of a line (the PATCH payloads) from now on; call before the page is used. */
export function collectSavedTexts(page: Page) {
  const saved: string[] = [];
  page.on("request", (request) => {
    if (request.method() !== "PATCH" || !/\/api\/lines\/[^/]+$/.test(new URL(request.url()).pathname)) return;
    const changes = request.postDataJSON().changes;
    if (typeof changes.text === "string") saved.push(changes.text);
  });
  return saved;
}

/** The stored text of a line editor, read exactly like the app's editorText: chips stand for their raw tag, ruby readings are left out, BR and block elements are newlines. */
export function rawLineText(editor: Locator) {
  return editor.evaluate((root) => {
    let text = "";
    const leaf = (node: Node): string | null => {
      if (node instanceof HTMLElement && node.hasAttribute("data-raw")) return node.getAttribute("data-raw");
      if (node instanceof HTMLElement && node.tagName === "RT") return "";
      if (node instanceof HTMLBRElement) return "\n";
      return node.nodeType === Node.TEXT_NODE ? (node.textContent ?? "") : null;
    };
    const visit = (node: Node) => {
      const own = leaf(node);
      if (own !== null) {
        text += own;
        return;
      }
      const block = node instanceof HTMLElement && (node.tagName === "DIV" || node.tagName === "P");
      if (block && text && !text.endsWith("\n")) text += "\n";
      node.childNodes.forEach(visit);
      if (block && node.nextSibling && !text.endsWith("\n")) text += "\n";
    };
    root.childNodes.forEach(visit);
    return text.replace(/\r/g, "");
  });
}

/** Selects a raw (code point) range of a line; chips and scope markers count as their raw text, bands and other wrappers are walked through. */
export function placeRawSelection(editor: Locator, start: number, end: number = start) {
  return editor.evaluate(
    (root, [from, to]) => {
      const pointAt = (target: number) => {
        let remaining = target;
        let found: { node: Node; offset: number } | null = null;
        const visit = (node: Node): boolean => {
          if (node instanceof HTMLElement && node.hasAttribute("data-raw")) {
            const length = Array.from(node.dataset.raw!).length;
            const parent = node.parentNode!;
            const index = Array.prototype.indexOf.call(parent.childNodes, node);
            if (remaining === 0) found = { node: parent, offset: index };
            else if (remaining <= length) found = { node: parent, offset: index + 1 };
            else remaining -= length;
            return found !== null;
          }
          if (node instanceof HTMLElement && node.tagName === "RT") return false;
          if (node.nodeType === Node.TEXT_NODE) {
            const points = Array.from(node.textContent ?? "");
            if (remaining > points.length) {
              remaining -= points.length;
              return false;
            }
            found = { node, offset: points.slice(0, remaining).join("").length };
            return true;
          }
          return Array.from(node.childNodes).some(visit);
        };
        Array.from(root.childNodes).some(visit);
        return found ?? { node: root, offset: root.childNodes.length };
      };
      const a = pointAt(from);
      const b = pointAt(to);
      const range = document.createRange();
      range.setStart(a.node, a.offset);
      range.setEnd(b.node, b.offset);
      const selection = window.getSelection()!;
      selection.removeAllRanges();
      selection.addRange(range);
    },
    [start, end],
  );
}
