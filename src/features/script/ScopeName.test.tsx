import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withMode } from "../shared/ModelCapabilitiesContext.fixture";
import { EmojiTextArea } from "./EmojiTextArea";
import { editorText, placeEditorSelection } from "./editorSelection";

function Harness({ initial, onText }: { initial: string; onText?: (text: string) => void }) {
  const [text, setText] = useState(initial);
  return <EmojiTextArea value={text} onChange={(next) => (setText(next), onText?.(next))} onCommit={vi.fn()} onTextFocus={vi.fn()} />;
}

const editor = () => screen.getByRole("textbox");
const tag = () => document.querySelector<HTMLElement>(".scope-name");
const placeCaret = (offset: number) => {
  act(() => {
    editor().focus();
    placeEditorSelection(editor(), offset);
    document.dispatchEvent(new Event("selectionchange"));
  });
};

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});
afterEach(() => vi.restoreAllMocks());

describe("scope name tag", () => {
  it("appears with the scope label and a close mark while the caret is inside a band", () => {
    render(withMode("tags", <Harness initial="あ<soft>いう</soft>え" />));
    expect(tag()).toBeNull();
    placeCaret(8);
    expect(tag()).not.toBeNull();
    expect(screen.getByRole("button", { name: "静かに" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "範囲を解除" })).toBeInTheDocument();
  });

  it("is absent outside bands, in a model without scopes, and when text is selected", () => {
    const { unmount } = render(withMode("tags", <Harness initial="あ<soft>いう</soft>え" />));
    placeCaret(0);
    expect(tag()).toBeNull();
    placeCaret(24);
    expect(tag()).toBeNull();
    unmount();
    render(withMode("emoji", <Harness initial="あ<soft>いう</soft>え" />));
    placeCaret(8);
    expect(tag()).toBeNull();
  });

  it("names the innermost band", () => {
    render(withMode("tags", <Harness initial="<whisper>あ<fast>い</fast>う</whisper>" />));
    placeCaret(9 + 1 + 6 + 1);
    expect(screen.getByRole("button", { name: "速く" })).toBeInTheDocument();
  });

  it("hides while typing and returns with an arrow key", () => {
    render(withMode("tags", <Harness initial="<soft>いう</soft>" />));
    placeCaret(7);
    expect(tag()).not.toBeNull();
    fireEvent(editor(), new InputEvent("beforeinput", { bubbles: true, cancelable: true, inputType: "insertText", data: "x" }));
    placeCaret(7);
    expect(tag()).toBeNull();
    fireEvent.keyDown(editor(), { key: "ArrowRight" });
    placeCaret(8);
    expect(tag()).not.toBeNull();
  });

  it("never takes focus: pressing on it is default-prevented and the editor stays active", () => {
    render(withMode("tags", <Harness initial="<soft>いう</soft>" />));
    placeCaret(7);
    const before = document.activeElement;
    expect(fireEvent.mouseDown(screen.getByRole("button", { name: "静かに" }))).toBe(false);
    expect(fireEvent.mouseDown(screen.getByRole("button", { name: "範囲を解除" }))).toBe(false);
    expect(document.activeElement).toBe(before);
  });

  it("removes both markers with the close mark, keeps the text, and undoes in one step", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="あ<soft>い[calm]う</soft>え" onText={onText} />));
    placeCaret(8);
    fireEvent.click(screen.getByRole("button", { name: "範囲を解除" }));
    expect(onText).toHaveBeenCalledTimes(2);
    expect(editorText(editor())).toBe("あい[calm]うえ");
    expect(tag()).toBeNull();
    fireEvent.keyDown(editor(), { code: "KeyZ", key: "z", metaKey: true });
    expect(editorText(editor())).toBe("あ<soft>い[calm]う</soft>え");
  });

  it("changes the scope by rewriting both markers, in one undo step", () => {
    render(withMode("tags", <Harness initial="あ<soft>いう</soft>え" />));
    placeCaret(8);
    fireEvent.click(screen.getByRole("button", { name: "静かに" }));
    const menu = screen.getByRole("menu");
    expect(menu.querySelectorAll("[role=menuitemradio]")).toHaveLength(7);
    fireEvent.click(screen.getByRole("menuitemradio", { name: "ささやき" }));
    expect(editorText(editor())).toBe("あ<whisper>いう</whisper>え");
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.keyDown(editor(), { code: "KeyZ", key: "z", metaKey: true });
    expect(editorText(editor())).toBe("あ<soft>いう</soft>え");
  });

  it("disables a scope that would nest the same effect, silently", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="<soft>あ<slow>い</slow>う</soft>" onText={onText} />));
    placeCaret(6 + 1 + 6 + 1);
    fireEvent.click(screen.getByRole("button", { name: "ゆっくり" }));
    const same = screen.getByRole("menuitemradio", { name: "静かに" });
    expect(same).toBeDisabled();
    fireEvent.click(same);
    expect(onText).not.toHaveBeenCalled();
    expect(screen.getByRole("menuitemradio", { name: "ささやき" })).toBeEnabled();
  });

  it("closes the menu with Escape without changing the text", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="<soft>いう</soft>" onText={onText} />));
    placeCaret(7);
    fireEvent.click(screen.getByRole("button", { name: "静かに" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(onText).not.toHaveBeenCalled();
  });

  it("works for an unclosed band by touching only its opening marker", () => {
    render(withMode("tags", <Harness initial="あ<slow>いう" />));
    placeCaret(8);
    fireEvent.click(screen.getByRole("button", { name: "範囲を解除" }));
    expect(editorText(editor())).toBe("あいう");
  });
});
