import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { withMode } from "../shared/ModelCapabilitiesContext.fixture";
import { chipAwareEdit, withoutInvisibleCharacters } from "./chipEditing";
import { EmojiTextArea } from "./EmojiTextArea";
import { placeEditorSelection } from "./editorSelection";

const ZWSP = String.fromCharCode(0x200b);
const WORD_JOINER = String.fromCharCode(0x2060);
const BIDI_MARK = String.fromCharCode(0x200e);
const ZWJ = String.fromCharCode(0x200d);

describe("invisible characters never reach the stored line", () => {
  it("drops zero-width spaces (the scope markers of copied preview text), word joiners and bidi marks, and keeps the emoji joiner", () => {
    const family = ["👨", "👩", "👧"].join(ZWJ);
    expect(withoutInvisibleCharacters(`${ZWSP}あ${WORD_JOINER}い${BIDI_MARK}${family}${ZWSP}`)).toBe(`あい${family}`);
  });

  it("strips them from text pasted over a selection that touches a chip", () => {
    Range.prototype.getBoundingClientRect = () => new DOMRect();
    render(withMode("tags", <EmojiTextArea value="[shy]あい" onChange={vi.fn()} onCommit={vi.fn()} onTextFocus={vi.fn()} />));
    const root = screen.getByRole("textbox");
    placeEditorSelection(root, 0, 6);
    expect(chipAwareEdit(root, "insertFromPaste", `${ZWSP}A${ZWSP}B`)).toMatchObject({ insert: "AB" });
  });

  it("strips them from a drop over a selection that touches a chip", () => {
    Range.prototype.getBoundingClientRect = () => new DOMRect();
    render(withMode("tags", <EmojiTextArea value="[shy]あい" onChange={vi.fn()} onCommit={vi.fn()} onTextFocus={vi.fn()} />));
    const root = screen.getByRole("textbox");
    placeEditorSelection(root, 0, 6);
    expect(chipAwareEdit(root, "insertFromDrop", `${ZWSP}A${ZWSP}B`)).toMatchObject({ start: 0, end: 6, insert: "AB" });
  });

  it("strips them from text the browser inserted itself (a drop at a plain caret) and keeps the caret after the visible text", () => {
    Range.prototype.getBoundingClientRect = () => new DOMRect();
    const seen = vi.fn();
    function Harness() {
      const [text, setText] = useState("あい");
      return <EmojiTextArea value={text} onChange={(next) => (setText(next), seen(next))} onCommit={vi.fn()} onTextFocus={vi.fn()} />;
    }
    render(withMode("tags", <Harness />));
    const root = screen.getByRole("textbox");
    const node = root.querySelector("span, div, p") ?? root;
    const target = Array.from(node.childNodes).find((child) => child.nodeType === Node.TEXT_NODE) ?? root.firstChild;
    act(() => {
      (target as Text).data = `あ${ZWSP}X${ZWSP}い`;
      fireEvent.input(root);
    });
    expect(seen).toHaveBeenLastCalledWith("あXい");
  });
});
