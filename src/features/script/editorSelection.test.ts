import { afterEach, describe, expect, it } from "vitest";
import { editorCaretOffset, editorCaretRangeAtPoint, editorText } from "./editorSelection";

afterEach(() => {
  document.body.replaceChildren();
  window.getSelection()?.removeAllRanges();
});

describe("editor selection", () => {
  it("counts Unicode code points and excludes ruby readings from the caret offset", () => {
    const editor = document.createElement("div");
    editor.innerHTML = "前<ruby><span>😊後</span><rt>えがおあと</rt></ruby>半";
    document.body.append(editor);
    const rubyBase = editor.querySelector("span")?.firstChild;
    expect(rubyBase).not.toBeNull();
    const range = document.createRange();
    range.setStart(rubyBase!, 3);
    range.collapse(true);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);

    expect(editorText(editor)).toBe("前😊後半");
    expect(editorCaretOffset(editor)).toBe(3);
  });

  it("resolves a browser point caret inside the editor", () => {
    const editor = document.createElement("div");
    editor.textContent = "前後";
    document.body.append(editor);
    const text = editor.firstChild!;
    Object.defineProperty(document, "caretPositionFromPoint", { configurable: true, value: () => ({ offsetNode: text, offset: 1 }) });

    const range = editorCaretRangeAtPoint(editor, 10, 10);

    expect(range?.startContainer).toBe(text);
    expect(range?.startOffset).toBe(1);
  });

  it("moves a caret returned inside a ruby reading outside the ruby token", () => {
    const editor = document.createElement("div");
    editor.innerHTML = "前<ruby><span class='ruby-base'>後</span><rt>あと</rt></ruby>半";
    document.body.append(editor);
    const reading = editor.querySelector("rt")!.firstChild!;
    const ruby = editor.querySelector("ruby")!;
    ruby.getBoundingClientRect = () => new DOMRect(20, 0, 20, 20);
    Object.defineProperty(document, "caretPositionFromPoint", { configurable: true, value: () => ({ offsetNode: reading, offset: 1 }) });

    const range = editorCaretRangeAtPoint(editor, 45, 10);

    expect(range?.startContainer).toBe(editor);
    expect(range?.startOffset).toBe(2);
  });

  it("moves a caret returned inside a chip to the chip's nearer edge, so a drop never splits a tag", () => {
    const editor = document.createElement("div");
    editor.innerHTML = 'あ<span data-raw="[shy]" contenteditable="false">てれ</span>い';
    document.body.append(editor);
    const chip = editor.querySelector("span")!;
    chip.getBoundingClientRect = () => new DOMRect(100, 0, 40, 20);
    const label = chip.firstChild!;
    Object.defineProperty(document, "caretPositionFromPoint", { configurable: true, value: () => ({ offsetNode: label, offset: 1 }) });

    const before = editorCaretRangeAtPoint(editor, 110, 10)!;
    expect([before.startContainer, before.startOffset]).toEqual([editor, 1]);
    const after = editorCaretRangeAtPoint(editor, 130, 10)!;
    expect([after.startContainer, after.startOffset]).toEqual([editor, 2]);
  });
});
