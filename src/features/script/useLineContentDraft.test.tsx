import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { DialogueLine } from "../../types";
import { useLineContentDraft } from "./useLineContentDraft";

const line = (text: string) => ({ id: "l1", text, stageDirection: "", pronunciations: [] }) as unknown as DialogueLine;

describe("useLineContentDraft", () => {
  it("takes the saved text again when the line changed behind a dirty draft and the edit is then committed", () => {
    const { result, rerender } = renderHook(({ current }) => useLineContentDraft(current, vi.fn(), vi.fn()), { initialProps: { current: line("あいうえお") } });
    act(() => result.current.update({ text: "あいうえお" }));
    // A split rewrites the line while the draft is still dirty; the commit that follows must not leave the old text on screen.
    rerender({ current: line("あい") });
    expect(result.current.draft.text).toBe("あいうえお");
    act(() => result.current.commit(true));
    expect(result.current.draft.text).toBe("あい");
  });

  it("takes a line that changed after its own edit came back, without waiting for a blur", () => {
    const { result, rerender } = renderHook(({ current }) => useLineContentDraft(current, vi.fn(), vi.fn()), { initialProps: { current: line("") } });
    act(() => result.current.update({ text: "あいうえお" }));
    // The line catches up with the typed text first; a later change (a keyboard split) is then not an edit of this draft.
    rerender({ current: line("あいうえお") });
    rerender({ current: line("あい") });
    expect(result.current.draft.text).toBe("あい");
  });

  it("keeps the typed text while the line still shows an older keystroke", () => {
    const { result, rerender } = renderHook(({ current }) => useLineContentDraft(current, vi.fn(), vi.fn()), { initialProps: { current: line("") } });
    act(() => result.current.update({ text: "あ" }));
    act(() => result.current.update({ text: "あい" }));
    rerender({ current: line("あ") });
    expect(result.current.draft.text).toBe("あい");
  });
});
