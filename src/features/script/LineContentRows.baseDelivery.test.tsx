import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import type { DialogueLine } from "../../types";
import { ModelCapabilitiesContext, type RegistryCapabilities } from "../shared/ModelCapabilitiesContext";
import { editorText, selectedEditorText } from "./editorSelection";
import { LineContentRows } from "./LineContentRows";

const line = { id: "l1", characterId: "c1", text: "こんにちは", baseDelivery: ["calm"] } as DialogueLine;
const withMode = (mode: "emoji" | "tags", children: ReactNode) => <ModelCapabilitiesContext.Provider value={{ capabilities: { expressionControl: mode } as RegistryCapabilities, selection: undefined }}>{children}</ModelCapabilitiesContext.Provider>;
const rows = () => <LineContentRows line={line} lineNumber={1} referenceNumber={1} characters={[]} busy={false} grouped={false} cueHead={false} captionSupported onUpdate={vi.fn()} onCommitContent={vi.fn()} onTextFocus={vi.fn()} onNotice={vi.fn()} onChangeCharacter={vi.fn()} />;

describe("inline base delivery label", () => {
  it("is shown on tags models inside the text wrap, before the editor and outside it", () => {
    const { container } = render(withMode("tags", rows()));
    const label = screen.getByRole("button", { name: "基本の話し方：落ち着いて" });
    const editor = container.querySelector<HTMLElement>(".line-text-editor")!;
    expect(label.parentElement).toBe(editor.parentElement);
    expect(label.parentElement).toHaveClass("line-text-editor-wrap");
    expect(label.compareDocumentPosition(editor) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(editor.contains(label)).toBe(false);
    expect(container.querySelector(".line-main")).not.toHaveClass("has-base-delivery");
  });

  it("adds nothing to the raw text: the editor text and a select-all copy ignore it (Backspace at the start is checked in the browser test)", () => {
    const { container } = render(withMode("tags", rows()));
    const editor = container.querySelector<HTMLElement>(".line-text-editor")!;
    expect(editorText(editor)).toBe("こんにちは");
    const range = document.createRange();
    range.selectNodeContents(editor);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    expect(selectedEditorText(editor)).toBe("こんにちは");
  });

  it("shows an empty value as a 指定なし label that still opens the picker", () => {
    render(
      withMode(
        "tags",
        <LineContentRows line={{ ...line, baseDelivery: [] } as DialogueLine} lineNumber={1} referenceNumber={1} characters={[]} busy={false} grouped={false} cueHead={false} captionSupported onUpdate={vi.fn()} onCommitContent={vi.fn()} onTextFocus={vi.fn()} onNotice={vi.fn()} onChangeCharacter={vi.fn()} />,
      ),
    );
    const label = screen.getByRole("button", { name: "基本の話し方：指定なし" });
    expect(label).toHaveClass("is-empty");
    fireEvent.click(label);
    expect(screen.getByRole("dialog", { name: "基本の話し方" })).toBeInTheDocument();
  });

  it("shows 指定なし for a malformed stored value instead of crashing", () => {
    for (const stored of ["calm", [3], { a: 1 }]) {
      const { unmount } = render(
        withMode(
          "tags",
          <LineContentRows
            line={{ ...line, baseDelivery: stored } as unknown as DialogueLine}
            lineNumber={1}
            referenceNumber={1}
            characters={[]}
            busy={false}
            grouped={false}
            cueHead={false}
            captionSupported
            onUpdate={vi.fn()}
            onCommitContent={vi.fn()}
            onTextFocus={vi.fn()}
            onNotice={vi.fn()}
            onChangeCharacter={vi.fn()}
          />,
        ),
      );
      expect(screen.getByRole("button", { name: "基本の話し方：指定なし" })).toBeInTheDocument();
      unmount();
    }
  });

  it("is absent on v4.1 even when values are stored", () => {
    render(withMode("emoji", rows()));
    expect(screen.queryByRole("button", { name: /基本の話し方/ })).toBeNull();
  });
});
