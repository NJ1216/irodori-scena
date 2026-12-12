// @vitest-environment jsdom
import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { LinePronunciation } from "../../types";
import { EmojiTextArea, wrapSelectionInLineEditor, type LineTextEditorElement } from "./EmojiTextArea";
import { editorText, placeEditorSelection } from "./editorSelection";

const ruby: LinePronunciation = { id: "p", start: 0, end: 2, text: "今日", reading: "きょう" };
let latest: { text: string; pronunciations: LinePronunciation[] };

/** Mimics the browser: the insertion edits the DOM at the selection, then fires a native input event. */
function fakeExecCommand(command: string, _ui: boolean, value?: string) {
  const selection = window.getSelection()!;
  const range = selection.getRangeAt(0);
  range.deleteContents();
  const node = range.startContainer;
  if (node.nodeType === Node.TEXT_NODE) (node as Text).insertData(range.startOffset, value ?? "");
  else node.insertBefore(document.createTextNode(value ?? ""), node.childNodes[range.startOffset] ?? null);
  const host = (node instanceof Element ? node : node.parentElement)!.closest(".line-text-editor")!;
  host.dispatchEvent(new Event("input", { bubbles: true }));
  return true;
}

function Harness() {
  const [state, setState] = useState({ text: "今日はいい天気", pronunciations: [ruby] });
  return (
    <>
      <EmojiTextArea
        value={state.text}
        pronunciations={state.pronunciations}
        onChange={(text, pronunciations) => {
          latest = { text, pronunciations };
          setState({ text, pronunciations });
        }}
        onCommit={() => undefined}
        onTextFocus={() => undefined}
      />
      <button type="button" onClick={() => wrapSelectionInLineEditor(screen.getByRole("textbox") as LineTextEditorElement, "whisper")}>
        wrap
      </button>
    </>
  );
}

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
  document.execCommand = fakeExecCommand as unknown as typeof document.execCommand;
});
afterEach(() => document.body.replaceChildren());

describe("wrapping a range that contains ruby through the real editor", () => {
  it("keeps the reading shifted behind the opening tag and undoes in one step", () => {
    const { container } = render(<Harness />);
    placeEditorSelection(screen.getByRole("textbox"), 0, 7);
    act(() => {
      fireEvent.click(screen.getByText("wrap"));
    });
    expect(editorText(screen.getByRole("textbox"))).toBe("<whisper>今日はいい天気</whisper>");
    expect(latest.pronunciations).toEqual([{ ...ruby, start: 9, end: 11 }]);
    expect(container.querySelectorAll("ruby")).toHaveLength(1);

    fireEvent.keyDown(screen.getByRole("textbox"), { code: "KeyZ", key: "z", metaKey: true });
    expect(latest.text).toBe("今日はいい天気");
    expect(latest.pronunciations).toEqual([ruby]);
    expect(container.querySelectorAll("ruby")).toHaveLength(1);
  });
});
