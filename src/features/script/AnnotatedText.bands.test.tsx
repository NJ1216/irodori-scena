import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LinePronunciation } from "../../types";
import { withMode } from "../shared/ModelCapabilitiesContext.fixture";
import { EmojiTextArea } from "./EmojiTextArea";
import { editorText, placeEditorSelection, selectedEditorText, selectionOffsets } from "./editorSelection";

function Harness({ initial, pronunciations = [], onText }: { initial: string; pronunciations?: LinePronunciation[]; onText?: (text: string, pronunciations: LinePronunciation[]) => void }) {
  const [text, setText] = useState(initial);
  return <EmojiTextArea value={text} pronunciations={pronunciations} onChange={(next, pron) => (setText(next), onText?.(next, pron))} onCommit={vi.fn()} onTextFocus={vi.fn()} />;
}

const editor = () => screen.getByRole("textbox");
const bands = () => Array.from(editor().querySelectorAll<HTMLElement>(".scope-band"));
const withoutZeroWidth = (value: string | null) => (value ?? "").split(String.fromCharCode(0x200b)).join("");
const markers = () => Array.from(editor().querySelectorAll<HTMLElement>(".scope-marker"));

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});
afterEach(() => vi.restoreAllMocks());

describe("scope bands", () => {
  it("wraps the enclosed text in a band, hides the markers and keeps the raw text", () => {
    render(withMode("tags", <Harness initial="あ<whisper>いう</whisper>え" />));
    expect(bands()).toHaveLength(1);
    expect(bands()[0]).toHaveAttribute("data-scope", "whisper");
    expect(bands()[0]).toHaveTextContent("いう");
    expect(bands()[0]).toHaveAttribute("data-scena-tooltip", "ささやき  whisper");
    expect(markers().map((node) => node.getAttribute("data-raw"))).toEqual(["<whisper>", "</whisper>"]);
    expect(markers().every((node) => node.getAttribute("contenteditable") === "false" && withoutZeroWidth(node.textContent) === "")).toBe(true);
    expect(withoutZeroWidth(editor().textContent)).toBe("あいうえ");
    expect(editorText(editor())).toBe("あ<whisper>いう</whisper>え");
  });

  it("nests different scopes and keeps the markers outside their own band", () => {
    render(withMode("tags", <Harness initial="<whisper>あ<fast>い</fast>う</whisper>" />));
    const outer = bands().find((node) => node.dataset.scope === "whisper")!;
    const inner = bands().find((node) => node.dataset.scope === "fast")!;
    expect(outer.contains(inner)).toBe(true);
    expect(inner).toHaveTextContent("い");
    expect(
      markers()
        .filter((node) => outer.contains(node))
        .map((node) => node.dataset.raw),
    ).toEqual(["<fast>", "</fast>"]);
    expect(editorText(editor())).toBe("<whisper>あ<fast>い</fast>う</whisper>");
  });

  it("draws the same scope twice in a row as two bands", () => {
    render(withMode("tags", <Harness initial="<soft>あ</soft>い<soft>う</soft>" />));
    expect(bands().map((node) => node.textContent)).toEqual(["あ", "う"]);
    expect(editorText(editor())).toBe("<soft>あ</soft>い<soft>う</soft>");
  });

  it("draws overlapping scopes without losing a character", () => {
    render(withMode("tags", <Harness initial="<slow>あ<fast>い</slow>う</fast>" />));
    const visible = (node: HTMLElement) => withoutZeroWidth(node.textContent);
    expect(
      bands()
        .filter((node) => node.dataset.scope === "slow")
        .map(visible),
    ).toEqual(["あい"]);
    expect(
      bands()
        .filter((node) => node.dataset.scope === "fast")
        .map(visible),
    ).toEqual(["い", "う"]);
    expect(withoutZeroWidth(editor().textContent)).toBe("あいう");
    expect(editorText(editor())).toBe("<slow>あ<fast>い</slow>う</fast>");
  });

  it("lists every enclosing scope in a band's hover text, outer first", () => {
    render(withMode("tags", <Harness initial="<whisper>あ<fast>い</fast>う</whisper>" />));
    const outer = bands().find((node) => node.dataset.scope === "whisper")!;
    const inner = bands().find((node) => node.dataset.scope === "fast")!;
    expect(outer).toHaveAttribute("data-scena-tooltip", "ささやき  whisper");
    expect(inner).toHaveAttribute("data-scena-tooltip", "ささやき  whisper　速く  fast");
  });

  it("lists all scope names where overlapping scopes meet", () => {
    render(withMode("tags", <Harness initial="<slow>あ<fast>い</slow>う</fast>" />));
    const both = bands().find((node) => node.dataset.scope === "fast" && node.textContent?.includes("い"))!;
    expect(both).toHaveAttribute("data-scena-tooltip", "ゆっくり  slow　速く  fast");
  });

  it("keeps a chip inside a band", () => {
    render(withMode("tags", <Harness initial="<soft>[sniffle]あ</soft>" />));
    expect(bands()[0].querySelector(".line-chip")).not.toBeNull();
    expect(editorText(editor())).toBe("<soft>[sniffle]あ</soft>");
  });

  it("runs an unclosed scope to the end of the line", () => {
    render(withMode("tags", <Harness initial="あ<slow>いう" />));
    expect(bands()).toHaveLength(1);
    expect(bands()[0]).toHaveTextContent("いう");
    expect(markers()).toHaveLength(1);
    expect(editorText(editor())).toBe("あ<slow>いう");
  });

  it("shows a stray closing marker as no band and keeps it in the text", () => {
    render(withMode("tags", <Harness initial="あ</soft>い" />));
    expect(bands()).toHaveLength(0);
    expect(markers()).toHaveLength(1);
    expect(editorText(editor())).toBe("あ</soft>い");
  });

  it("draws a band across a newline", () => {
    render(withMode("tags", <Harness initial={"<fast>あ\nい</fast>"} />));
    expect(bands()).toHaveLength(1);
    expect(editorText(editor())).toBe("<fast>あ\nい</fast>");
  });

  it("draws no bands in a v4.1 line and dims the markup", () => {
    render(withMode("emoji", <Harness initial="<soft>あ</soft>" />));
    expect(bands()).toHaveLength(0);
    expect(markers()).toHaveLength(0);
    expect(editorText(editor())).toBe("<soft>あ</soft>");
  });
});

describe("scope bands and ruby", () => {
  const ruby = (start: number, end: number): LinePronunciation => ({ id: "r1", start, end, text: "東京", reading: "とうきょう" });

  it("keeps a ruby word inside a band, in raw coordinates", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="<soft>東京</soft>い" pronunciations={[ruby(6, 8)]} onText={onText} />));
    expect(bands()[0].querySelector("ruby .ruby-base")).toHaveTextContent("東京");
    placeEditorSelection(editor(), 8);
    expect(selectionOffsets(editor())?.end).toBe(8);
    expect(editorText(editor())).toBe("<soft>東京</soft>い");
    expect(onText).not.toHaveBeenCalled();
  });

  it("keeps the ruby word after a band at its raw offset", () => {
    render(withMode("tags", <Harness initial="<soft>あ</soft>東京" pronunciations={[ruby(14, 16)]} />));
    expect(editor().querySelector("ruby .ruby-base")).toHaveTextContent("東京");
    placeEditorSelection(editor(), 16);
    expect(selectionOffsets(editor())?.end).toBe(16);
  });

  it("leaves a ruby word undrawn when a band starts inside its base, without touching the stored text or reading", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="東<soft>京</soft>" pronunciations={[ruby(0, 8)]} onText={onText} />));
    expect(editor().querySelector("ruby")).toBeNull();
    expect(editorText(editor())).toBe("東<soft>京</soft>");
    expect(onText).not.toHaveBeenCalled();
  });
});

describe("editing next to scope markers", () => {
  it("copies the raw text including both markers", () => {
    render(withMode("tags", <Harness initial="あ<whisper>い</whisper>う" />));
    placeEditorSelection(editor(), 0, 22);
    expect(selectedEditorText(editor())).toBe("あ<whisper>い</whisper>う");
  });

  it("Backspace right after the closing marker removes the whole marker in one undo step", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="<whisper>あ</whisper>い" onText={onText} />));
    placeEditorSelection(editor(), 1 + 9 + 1 + 10 - 1);
    fireEvent.keyDown(editor(), { key: "Backspace" });
    expect(onText).toHaveBeenLastCalledWith("<whisper>あい", expect.anything());
    expect(bands()).toHaveLength(1);
    fireEvent.keyDown(editor(), { code: "KeyZ", key: "z", metaKey: true });
    expect(onText).toHaveBeenLastCalledWith("<whisper>あ</whisper>い", expect.anything());
  });

  it("Backspace right after the opening marker removes only that marker and leaves the stray close", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="<whisper>あ</whisper>い" onText={onText} />));
    placeEditorSelection(editor(), 9);
    fireEvent.keyDown(editor(), { key: "Backspace" });
    expect(onText).toHaveBeenLastCalledWith("あ</whisper>い", expect.anything());
    expect(bands()).toHaveLength(0);
    expect(markers()).toHaveLength(1);
  });

  it("Delete right before the opening marker removes the whole marker", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="う<soft>あ</soft>" onText={onText} />));
    placeEditorSelection(editor(), 1);
    fireEvent.keyDown(editor(), { key: "Delete" });
    expect(onText).toHaveBeenLastCalledWith("うあ</soft>", expect.anything());
  });
});
