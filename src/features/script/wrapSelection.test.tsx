// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { wrapSelectionInLineEditor } from "./EmojiTextArea";
import { editorText, placeEditorSelection } from "./editorSelection";
import { isGroupingHistory } from "./lineTextLocalHistory";
import { updatePronunciationsForText } from "./linePronunciations";

let editor: HTMLDivElement;
let groupedDuringEdits: boolean[] = [];
const insertText = vi.fn((command: string, _ui: boolean, value?: string) => {
  groupedDuringEdits.push(isGroupingHistory());
  const range = window.getSelection()!.getRangeAt(0);
  if (command === "delete") {
    range.deleteContents();
    return true;
  }
  range.deleteContents();
  const node = range.startContainer;
  if (node.nodeType === Node.TEXT_NODE) (node as Text).insertData(range.startOffset, value ?? "");
  else node.insertBefore(document.createTextNode(value ?? ""), node.childNodes[range.startOffset] ?? null);
  return true;
});

function mount(html: string, asText = false) {
  editor = document.createElement("div");
  editor.className = "line-text-editor";
  editor.contentEditable = "true";
  if (asText) editor.textContent = html;
  else editor.innerHTML = html;
  document.body.append(editor);
  return editor;
}

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
  insertText.mockClear();
  groupedDuringEdits = [];
  document.execCommand = insertText as unknown as typeof document.execCommand;
});
afterEach(() => editor?.remove());

describe("wrapSelectionInLineEditor", () => {
  it("wraps the selection in the scope", () => {
    mount("あいうえお");
    placeEditorSelection(editor, 1, 3);
    expect(wrapSelectionInLineEditor(editor, "whisper")).toBe("wrapped");
    expect(editorText(editor)).toBe("あ<whisper>いう</whisper>えお");
  });

  it("inserts an empty pair at a caret", () => {
    mount("あいうえお");
    placeEditorSelection(editor, 2);
    expect(wrapSelectionInLineEditor(editor, "soft")).toBe("wrapped");
    expect(editorText(editor)).toBe("あい<soft></soft>うえお");
  });

  it("refuses to nest the same scope and leaves the text untouched", () => {
    mount("<soft>あい</soft>", true);
    placeEditorSelection(editor, 7, 8);
    expect(wrapSelectionInLineEditor(editor, "soft")).toBe("refused");
    expect(insertText).not.toHaveBeenCalled();
    expect(editorText(editor)).toBe("<soft>あい</soft>");
  });

  it("nests a different scope", () => {
    mount("<soft>あい</soft>", true);
    placeEditorSelection(editor, 7, 8);
    expect(wrapSelectionInLineEditor(editor, "fast")).toBe("wrapped");
    expect(editorText(editor)).toBe("<soft>あ<fast>い</fast></soft>");
  });

  it("keeps ruby readings out of the offsets and leaves the ruby element intact", () => {
    mount('前<ruby data-pronunciation-id="p"><span class="ruby-base">漢字</span><rt contenteditable="false"><span>かんじ</span></rt></ruby>後');
    placeEditorSelection(editor, 1, 4);
    expect(wrapSelectionInLineEditor(editor, "whisper")).toBe("wrapped");
    expect(editorText(editor)).toBe("前<whisper>漢字後</whisper>");
    expect(editor.querySelector("ruby rt")?.textContent).toBe("かんじ");
    expect(editor.querySelector("ruby .ruby-base")?.textContent).toBe("漢字");
  });

  it("snaps a selection that starts inside an existing tag so the markup stays balanced", () => {
    mount("<soft>あ</soft>い", true);
    placeEditorSelection(editor, 3, 7);
    expect(wrapSelectionInLineEditor(editor, "fast")).toBe("wrapped");
    expect(editorText(editor)).toBe("<fast><soft>あ</soft></fast>い");
  });

  it("performs both insertions inside one history group", () => {
    mount("あいうえお");
    placeEditorSelection(editor, 1, 3);
    wrapSelectionInLineEditor(editor, "whisper");
    expect(groupedDuringEdits).toEqual([true, true]);
    expect(isGroupingHistory()).toBe(false);
  });

  it("rolls the closing tag back and reports a refusal when the second insertion cannot be placed", () => {
    mount("あいうえお");
    placeEditorSelection(editor, 1, 3);
    const real = window.getSelection.bind(window);
    let calls = 0;
    const spy = vi.spyOn(window, "getSelection").mockImplementation(() => {
      // Calls: selectionOffsets, placeEditorSelection(end), the insertion, then the second placement fails.
      calls += 1;
      return calls === 4 ? null : real();
    });
    expect(wrapSelectionInLineEditor(editor, "whisper")).toBe("refused");
    spy.mockRestore();
    expect(editorText(editor)).toBe("あいうえお");
  });

  it("checks nesting even without a selection (caret falls back to the end)", () => {
    mount("<soft>あい", true);
    window.getSelection()!.removeAllRanges();
    editor.focus();
    window.getSelection()!.removeAllRanges();
    expect(wrapSelectionInLineEditor(editor, "soft")).toBe("wrapped");
    expect(editorText(editor)).toBe("<soft>あい<soft></soft>");
  });

  it("keeps a ruby whole when the selection covers only part of its base", () => {
    mount('前<ruby data-pronunciation-id="p"><span class="ruby-base">漢字</span><rt contenteditable="false"><span>かんじ</span></rt></ruby>後');
    placeEditorSelection(editor, 2, 3);
    const steps: string[] = [];
    document.execCommand = ((command: string, ui: boolean, value?: string) => {
      const ok = insertText(command, ui, value);
      steps.push(editorText(editor));
      return ok;
    }) as unknown as typeof document.execCommand;
    expect(wrapSelectionInLineEditor(editor, "whisper")).toBe("wrapped");
    expect(editorText(editor)).toBe("前<whisper>漢字</whisper>後");
    const ruby = editor.querySelector("ruby")!;
    expect(ruby.querySelector(".ruby-base")?.textContent).toBe("漢字");
    expect(ruby.querySelector("rt")?.textContent).toBe("かんじ");
    expect(ruby.previousSibling?.textContent).toContain("<whisper>");
    expect(ruby.nextSibling?.textContent).toContain("</whisper>");
    // Fold the per-insertion text changes the way the editor does: the reading follows its base.
    let text = "前漢字後";
    let pronunciations = [{ id: "p", start: 1, end: 3, text: "漢字", reading: "かんじ" }];
    for (const step of steps) {
      pronunciations = updatePronunciationsForText(text, step, pronunciations);
      text = step;
    }
    expect(pronunciations).toEqual([{ id: "p", start: 10, end: 12, text: "漢字", reading: "かんじ" }]);
  });
});
