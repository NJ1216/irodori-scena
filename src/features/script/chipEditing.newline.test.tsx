import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { withMode } from "../shared/ModelCapabilitiesContext.fixture";
import { chipAwareEdit } from "./chipEditing";
import { EmojiTextArea } from "./EmojiTextArea";
import { placeEditorSelection } from "./editorSelection";

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
  render(withMode("tags", <EmojiTextArea value="[shy]あい" onChange={vi.fn()} onCommit={vi.fn()} onTextFocus={vi.fn()} />));
});

describe("text inserted over a selection that touches a chip", () => {
  it.each([
    ["CRLF", "A\r\nB"],
    ["a lone CR", "A\rB"],
  ])("stores %s as a single newline", (_name, pasted) => {
    const root = screen.getByRole("textbox");
    placeEditorSelection(root, 0, 6);
    expect(chipAwareEdit(root, "insertFromPaste", pasted)).toMatchObject({ start: 0, end: 6, insert: "A\nB" });
  });
});
