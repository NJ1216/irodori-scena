import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { withMode } from "../shared/ModelCapabilitiesContext.fixture";
import { EmojiTextArea } from "./EmojiTextArea";
import { placeEditorSelection } from "./editorSelection";

function Harness({ initial, onText }: { initial: string; onText: (text: string) => void }) {
  const [text, setText] = useState(initial);
  return <EmojiTextArea value={text} onChange={(next) => (setText(next), onText(next))} onCommit={vi.fn()} onTextFocus={vi.fn()} />;
}

const editor = () => screen.getByRole("textbox");

/** Fires a native beforeinput; returns true when the app took the edit over (the event was cancelled). */
function beforeInput(inputType: string, data: string | null = null) {
  let handled = false;
  act(() => {
    handled = !editor().dispatchEvent(new InputEvent("beforeinput", { inputType, data, cancelable: true, bubbles: true }));
  });
  return handled;
}

function setup(text: string, from: number, to: number = from) {
  const onText = vi.fn();
  render(withMode("tags", <Harness initial={text} onText={onText} />));
  placeEditorSelection(editor(), from, to);
  return onText;
}

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});

describe("edits next to a chip are applied to the raw text", () => {
  it("Backspace on the text before a chip", () => {
    const onText = setup("あ[calm]う", 1);
    expect(beforeInput("deleteContentBackward")).toBe(true);
    expect(onText).toHaveBeenLastCalledWith("[calm]う");
  });

  it("Delete from the start of the line", () => {
    const onText = setup("あ[calm]う", 0);
    expect(beforeInput("deleteContentForward")).toBe(true);
    expect(onText).toHaveBeenLastCalledWith("[calm]う");
  });

  it("Backspace on the text before a trailing chip", () => {
    const onText = setup("う[calm]", 1);
    expect(beforeInput("deleteContentBackward")).toBe(true);
    expect(onText).toHaveBeenLastCalledWith("[calm]");
  });

  it("deleting a selection that spans a chip", () => {
    const onText = setup("あ[shy]い[calm][sleepy]う", 0, 7);
    expect(beforeInput("deleteContentBackward")).toBe(true);
    expect(onText).toHaveBeenLastCalledWith("[calm][sleepy]う");
  });

  it("Delete over the same selection", () => {
    const onText = setup("あ[shy]い[calm][sleepy]う", 0, 7);
    expect(beforeInput("deleteContentForward")).toBe(true);
    expect(onText).toHaveBeenLastCalledWith("[calm][sleepy]う");
  });

  it("typing over the selection replaces it as one change and keeps the caret after the new text", () => {
    const onText = setup("あ[shy]い[calm][sleepy]う", 0, 7);
    expect(beforeInput("insertText", "Q")).toBe(true);
    expect(onText).toHaveBeenLastCalledWith("Q[calm][sleepy]う");
    expect(onText).toHaveBeenCalledTimes(1);
  });

  it("Shift+Enter next to a chip writes one newline into the raw text", () => {
    const onText = setup("あ[shy]い", 1);
    expect(beforeInput("insertLineBreak")).toBe(true);
    expect(onText).toHaveBeenLastCalledWith("あ\n[shy]い");
  });

  it("leaves Shift+Enter away from a chip to the browser", () => {
    const onText = setup("あい[shy]", 1);
    expect(beforeInput("insertLineBreak")).toBe(false);
    expect(onText).not.toHaveBeenCalled();
  });

  it("cutting a selection that spans a chip puts the raw tags on the clipboard", () => {
    const onText = setup("あ[shy]い", 0, 7);
    const setData = vi.fn();
    fireEvent.cut(editor(), { clipboardData: { setData } });
    expect(setData).toHaveBeenCalledWith("text/plain", "あ[shy]い");
    expect(onText).toHaveBeenLastCalledWith("");
  });

  it("leaves edits that do not touch a chip to the browser", () => {
    const onText = setup("あい[shy]う", 1);
    expect(beforeInput("deleteContentBackward")).toBe(false);
    expect(beforeInput("insertText", "x")).toBe(false);
    expect(onText).not.toHaveBeenCalled();
  });

  it("leaves a plain insertion at a caret next to a chip to the browser", () => {
    const onText = setup("あ[shy]い", 1);
    expect(beforeInput("insertText", "x")).toBe(false);
    expect(onText).not.toHaveBeenCalled();
  });

  it("applies a composition over a selection that spans a chip as one raw change", () => {
    const onText = setup("あ[shy]い[calm][sleepy]う", 0, 7);
    fireEvent.compositionStart(editor());
    fireEvent.compositionEnd(editor(), { data: "か" });
    expect(onText).toHaveBeenCalledTimes(1);
    expect(onText).toHaveBeenLastCalledWith("か[calm][sleepy]う");
  });

  it("does not stay stuck in composition when its end never arrives", () => {
    setup("あ[shy]い", 1);
    fireEvent.compositionStart(editor());
    fireEvent.blur(editor());
    expect(beforeInput("deleteContentBackward")).toBe(true);
  });

  it("does not take over edits during IME composition", () => {
    const onText = setup("あ[shy]い", 1);
    fireEvent.compositionStart(editor());
    expect(beforeInput("deleteContentBackward")).toBe(false);
    expect(onText).not.toHaveBeenCalled();
  });
});
