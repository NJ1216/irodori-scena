import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { withMode } from "../shared/ModelCapabilitiesContext.fixture";
import { chipDeletionRange } from "./chipDeletion";
import { chipAwareEdit } from "./chipEditing";
import { EmojiTextArea } from "./EmojiTextArea";
import { placeEditorSelection } from "./editorSelection";

const CHAIN = "[calm][shy][sleepy]"; // 6 + 5 + 8 = 19 code points, drawn as one collapsed chip

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
  render(withMode("tags", <EmojiTextArea value={`あ${CHAIN}い`} onChange={vi.fn()} onCommit={vi.fn()} onTextFocus={vi.fn()} />));
});

describe("a collapsed chain of three tags is taken apart one tag at a time", () => {
  it("Backspace at its end removes the last tag", () => {
    const root = screen.getByRole("textbox");
    placeEditorSelection(root, 20);
    expect(chipDeletionRange(root, "Backspace")).toEqual({ start: 12, end: 20, caret: 20 });
    expect(chipAwareEdit(root, "deleteContentBackward", null)).toMatchObject({ start: 12, end: 20, insert: "" });
  });

  it("Delete at its start removes the first tag", () => {
    const root = screen.getByRole("textbox");
    placeEditorSelection(root, 1);
    expect(chipDeletionRange(root, "Delete")).toEqual({ start: 1, end: 7, caret: 1 });
    expect(chipAwareEdit(root, "deleteContentForward", null)).toMatchObject({ start: 1, end: 7, insert: "" });
  });

  it("a selection over the whole chip still removes all of it", () => {
    const root = screen.getByRole("textbox");
    placeEditorSelection(root, 1, 20);
    expect(chipAwareEdit(root, "deleteContentBackward", null)).toMatchObject({ start: 1, end: 20 });
  });
});
