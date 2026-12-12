// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { chipRaw } from "./annotationDom";
import { chipDeletionRange } from "./chipDeletion";
import { editorText, placeEditorSelection, selectionOffsets } from "./editorSelection";

let editor: HTMLDivElement;

const chip = (raw: string, label: string) => `<span class="line-chip" contenteditable="false" data-raw="${raw}"><span>${label}</span></span>`;

function mount(html: string) {
  editor = document.createElement("div");
  editor.className = "line-text-editor";
  editor.contentEditable = "true";
  editor.innerHTML = html;
  document.body.append(editor);
  return editor;
}

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});
afterEach(() => editor?.remove());

describe("chips in the editor DOM", () => {
  it("reads a chip as its raw tag and never as its label", () => {
    mount(chip("[shy]", "照れて") + "こんにちは");
    expect(editorText(editor)).toBe("[shy]こんにちは");
    expect(chipRaw(editor.querySelector(".line-chip")!)).toBe("[shy]");
  });

  it("counts a chip as its raw length in every selection offset", () => {
    mount("あ" + chip("[soft breathy giggle]", "くすくす笑う") + "い");
    placeEditorSelection(editor, 22);
    expect(selectionOffsets(editor)).toMatchObject({ start: 22, end: 22 });
    placeEditorSelection(editor, 1, 22);
    expect(selectionOffsets(editor)).toMatchObject({ start: 1, end: 22 });
    placeEditorSelection(editor, 23);
    expect(selectionOffsets(editor)).toMatchObject({ start: 23, end: 23 });
  });

  it("round-trips every offset around chips and a ruby word, snapping the inside of a chip to its far edge", () => {
    mount("あ" + chip("[shy]", "照れて") + '<ruby data-pronunciation-id="p"><span class="ruby-base">漢字</span><rt contenteditable="false"><span>かんじ</span></rt></ruby>' + chip("[calm]", "落ち着いて"));
    expect(editorText(editor)).toBe("あ[shy]漢字[calm]");
    const total = Array.from(editorText(editor)).length;
    for (let offset = 0; offset <= total; offset += 1) {
      expect(placeEditorSelection(editor, offset)).toBe(true);
      const inShy = offset > 1 && offset < 6;
      const inCalm = offset > 8 && offset < 14;
      const expected = inShy ? 6 : inCalm ? 14 : offset;
      expect(selectionOffsets(editor)?.start, "offset " + offset).toBe(expected);
    }
  });

  it("finds the chip a Backspace or Delete would hit", () => {
    mount("あ" + chip("[shy]", "照れて") + "い");
    placeEditorSelection(editor, 6);
    expect(chipDeletionRange(editor, "Backspace")).toEqual({ start: 1, end: 6, caret: 6 });
    expect(chipDeletionRange(editor, "Delete")).toBeNull();
    placeEditorSelection(editor, 1);
    expect(chipDeletionRange(editor, "Delete")).toEqual({ start: 1, end: 6, caret: 1 });
    expect(chipDeletionRange(editor, "Backspace")).toBeNull();
    placeEditorSelection(editor, 0);
    expect(chipDeletionRange(editor, "Backspace")).toBeNull();
    placeEditorSelection(editor, 1, 6);
    expect(chipDeletionRange(editor, "Backspace")).toBeNull();
  });

  it("finds a chip at the start of a line made only of chips", () => {
    mount(chip("[shy]", "照れて") + chip("[calm]", "落ち着いて"));
    placeEditorSelection(editor, 5);
    expect(chipDeletionRange(editor, "Backspace")).toEqual({ start: 0, end: 5, caret: 5 });
    placeEditorSelection(editor, 11);
    expect(chipDeletionRange(editor, "Backspace")).toEqual({ start: 5, end: 11, caret: 11 });
  });
});
