import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { TtsProjectSelection, TtsRegistry } from "../../types";
import { ModelCapabilitiesProvider } from "../shared/ModelCapabilitiesProvider";
import { modelRegistryCache } from "../shared/modelRegistryCache";
import { ExpressionPaletteMenu } from "./ExpressionPaletteMenu";

const selection: TtsProjectSelection = { engine: { repo: "e", commit: "c", externalId: null }, model: { repo: "m", revision: "r" }, codecRevision: "c", optimizationProfile: "compatible" };
const withControl = (expressionControl: "emoji" | "tags") => modelRegistryCache.setTts({ version: 1, defaultEngineId: null, defaultModelId: null, engines: [], models: [], libraries: [], projectSelection: selection, selectedModelCapabilities: { expressionControl } } as TtsRegistry);

describe("ExpressionPaletteMenu", () => {
  beforeEach(() => modelRegistryCache.reset());

  it("selects the emoji body by default and without a provider", () => {
    render(<ExpressionPaletteMenu onInsertEmoji={vi.fn()} onInsertExpression={vi.fn()} />);
    expect(screen.getByLabelText("表情パレットメニュー")).toHaveAttribute("data-expression-control", "emoji");
    expect(document.querySelectorAll(".emoji-palette button")).toHaveLength(45);
  });

  it("selects the tag palette for a tags model", () => {
    withControl("tags");
    render(
      <ModelCapabilitiesProvider selection={selection}>
        <ExpressionPaletteMenu onInsertEmoji={vi.fn()} onInsertExpression={vi.fn()} />
      </ModelCapabilitiesProvider>,
    );
    expect(screen.getByLabelText("表情パレットメニュー")).toHaveAttribute("data-expression-control", "tags");
    expect(document.querySelectorAll(".emoji-palette button")).toHaveLength(0);
    expect(screen.getByTestId("expression-tag-palette")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "表情パレットをピン留め" })).toBeInTheDocument();
  });

  it("stays on the emoji body for an emoji model", () => {
    withControl("emoji");
    render(
      <ModelCapabilitiesProvider selection={selection}>
        <ExpressionPaletteMenu onInsertEmoji={vi.fn()} onInsertExpression={vi.fn()} />
      </ModelCapabilitiesProvider>,
    );
    expect(screen.getByLabelText("表情パレットメニュー")).toHaveAttribute("data-expression-control", "emoji");
  });

  it("inserts from a keyboard-focused chip at the editor's last caret", async () => {
    withControl("tags");
    const onInsertExpression = vi.fn(() => "inserted" as const);
    render(
      <ModelCapabilitiesProvider selection={selection}>
        <div className="line-text-editor" contentEditable suppressContentEditableWarning data-testid="editor">
          こんにちは
        </div>
        <ExpressionPaletteMenu onInsertEmoji={vi.fn()} onInsertExpression={onInsertExpression} />
      </ModelCapabilitiesProvider>,
    );
    const editor = screen.getByTestId("editor");
    const range = document.createRange();
    range.setStart(editor.firstChild!, 2);
    range.collapse(true);
    editor.focus();
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    document.dispatchEvent(new Event("selectionchange"));
    const chip = screen.getByRole("button", { name: "楽しく" });
    chip.focus();
    window.getSelection()!.removeAllRanges();
    await userEvent.setup().keyboard("{Enter}");
    expect(onInsertExpression).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(editor);
    expect(window.getSelection()!.getRangeAt(0).startOffset).toBe(2);
  });

  it("forgets the editor caret once focus moves to another text field, so a chip never inserts into a stale line", async () => {
    withControl("tags");
    const onInsertExpression = vi.fn(() => "inserted" as const);
    render(
      <ModelCapabilitiesProvider selection={selection}>
        <div className="line-text-editor" contentEditable suppressContentEditableWarning data-testid="editor">
          こんにちは
        </div>
        <textarea aria-label="演出" />
        <ExpressionPaletteMenu onInsertEmoji={vi.fn()} onInsertExpression={onInsertExpression} />
      </ModelCapabilitiesProvider>,
    );
    const editor = screen.getByTestId("editor");
    const range = document.createRange();
    range.setStart(editor.firstChild!, 2);
    range.collapse(true);
    editor.focus();
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    document.dispatchEvent(new Event("selectionchange"));
    screen.getByLabelText("演出").focus();
    const chip = screen.getByRole("button", { name: "楽しく" });
    chip.focus();
    await userEvent.setup().keyboard("{Enter}");
    expect(onInsertExpression).toHaveBeenCalledTimes(1);
    expect(document.activeElement).not.toBe(editor);
  });

  it("counts focus inside the variant bubble as focus inside the palette", async () => {
    withControl("tags");
    const user = userEvent.setup();
    render(
      <ModelCapabilitiesProvider selection={selection}>
        <div className="line-text-editor" contentEditable suppressContentEditableWarning data-testid="editor">
          こんにちは
        </div>
        <ExpressionPaletteMenu onInsertEmoji={vi.fn()} onInsertExpression={vi.fn()} />
      </ModelCapabilitiesProvider>,
    );
    const menu = document.querySelector(".main-window-expression-menu")!;
    act(() => screen.getByRole("button", { name: "楽しく" }).focus());
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("button", { name: "元気に" })).toHaveFocus();
    expect(menu).toHaveClass("is-engaged");
    act(() => screen.getByTestId("editor").focus());
    expect(menu).not.toHaveClass("is-engaged");
  });
});
