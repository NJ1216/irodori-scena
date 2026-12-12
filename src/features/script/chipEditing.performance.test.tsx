import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withMode } from "../shared/ModelCapabilitiesContext.fixture";
import { chipAwareEdit, chipRanges } from "./chipEditing";
import { EmojiTextArea } from "./EmojiTextArea";
import { placeEditorSelection } from "./editorSelection";

const unit = "あいうえお[calm]かきくけこ";
const text = unit.repeat(200);

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
  render(withMode("tags", <EmojiTextArea value={text} onChange={vi.fn()} onCommit={vi.fn()} onTextFocus={vi.fn()} />));
});
afterEach(() => vi.restoreAllMocks());

// Cost is counted in range clones, not time: every offset computed by cloning from the line start makes a keystroke O(tags x characters).
describe("chip editing cost on a long line with many tags", () => {
  it("finds every chip in one walk, at the right offsets", () => {
    const clone = vi.spyOn(Range.prototype, "cloneContents");
    const ranges = chipRanges(screen.getByRole("textbox"));
    expect(ranges).toHaveLength(200);
    expect(ranges[0]).toMatchObject({ start: 5, end: 11 });
    expect(ranges[199]).toMatchObject({ start: 199 * 16 + 5, end: 199 * 16 + 11 });
    expect(clone).not.toHaveBeenCalled();
  });

  it("types a plain character without looking at any chip", () => {
    const root = screen.getByRole("textbox");
    placeEditorSelection(root, 1000);
    const clone = vi.spyOn(Range.prototype, "cloneContents");
    expect(chipAwareEdit(root, "insertText", "x")).toBeNull();
    expect(clone).not.toHaveBeenCalled();
  });

  it("still removes a chip at the caret with Backspace in a bounded number of clones", () => {
    const root = screen.getByRole("textbox");
    placeEditorSelection(root, 11);
    const clone = vi.spyOn(Range.prototype, "cloneContents");
    expect(chipAwareEdit(root, "deleteContentBackward", null)).toMatchObject({ start: 5, end: 11 });
    expect(clone.mock.calls.length).toBeLessThanOrEqual(3);
  });
});
