import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withMode } from "../shared/ModelCapabilitiesContext.fixture";
import { EmojiTextArea } from "./EmojiTextArea";
import { editorText, placeEditorSelection, selectionOffsets } from "./editorSelection";
import type { LinePronunciation } from "../../types";

function Harness({ initial, pronunciations = [], onText }: { initial: string; pronunciations?: LinePronunciation[]; onText?: (text: string) => void }) {
  const [text, setText] = useState(initial);
  return <EmojiTextArea value={text} pronunciations={pronunciations} onChange={(next) => (setText(next), onText?.(next))} onCommit={vi.fn()} onTextFocus={vi.fn()} />;
}

const editor = () => screen.getByRole("textbox");
const chips = () => Array.from(editor().querySelectorAll<HTMLElement>(".line-chip"));
const golds = () => Array.from(editor().querySelectorAll<HTMLElement>(".line-delivery-text"));

beforeEach(() => {
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});
afterEach(() => vi.restoreAllMocks());

describe("expression chips in a v5 line", () => {
  it("shows one chip and the text, and the editor text stays the raw string", () => {
    render(withMode("tags", <Harness initial="[sniffle]こんにちは" />));
    expect(chips()).toHaveLength(1);
    expect(chips()[0]).toHaveAttribute("data-raw", "[sniffle]");
    expect(chips()[0]).toHaveAttribute("contenteditable", "false");
    expect(chips()[0]).toHaveTextContent("鼻をすする");
    expect(editor()).toHaveTextContent("こんにちは");
    expect(editorText(editor())).toBe("[sniffle]こんにちは");
  });

  it("hovers as label, two spaces, tag", () => {
    render(withMode("tags", <Harness initial="[sniffle]あ" />));
    expect(chips()[0]).toHaveAttribute("data-scena-tooltip", "鼻をすする  sniffle");
  });

  it("counts a long sound tag as its raw length", () => {
    render(withMode("tags", <Harness initial="[soft breathy giggle]あ" />));
    expect(chips()[0]).toHaveTextContent("くすくす笑う");
    placeEditorSelection(editor(), 22);
    expect(selectionOffsets(editor())?.end).toBe(22);
  });

  it("shows an unknown valid tag as a neutral pill with the English tag", () => {
    render(withMode("tags", <Harness initial="[whatever happens]あ" />));
    expect(chips()[0]).toHaveTextContent("whatever happens");
    expect(chips()[0]).toHaveAttribute("data-kind", "free");
    expect(chips()[0]).toHaveAttribute("data-scena-tooltip", "whatever happens");
  });

  it("leaves [ソフト] as plain text and flags it as invalid without any wording", () => {
    render(withMode("tags", <Harness initial="[ソフト]あ" />));
    expect(chips()).toHaveLength(0);
    expect(editor().querySelector(".line-foreign")).toBeNull();
    expect(editor()).toHaveTextContent("[ソフト]あ");
    const flagged = Array.from(editor().querySelectorAll("[data-invalid]"));
    expect(flagged.map((node) => node.textContent)).toEqual(["[ソフト]"]);
    expect(flagged[0]).not.toHaveAttribute("data-scena-tooltip");
    expect(flagged[0]).not.toHaveAttribute("title");
    expect(editorText(editor())).toBe("[ソフト]あ");
  });

  it("does not flag a lone bracket, a bracket without non-ASCII letters, or the same text in a v4.1 line", () => {
    render(withMode("tags", <Harness initial="[ソフト あ[12]" />));
    expect(editor().querySelector("[data-invalid]")).toBeNull();
    cleanup();
    render(withMode("emoji", <Harness initial="[ソフト]あ" />));
    expect(editor().querySelector("[data-invalid]")).toBeNull();
  });

  it("leaves a ruby word undrawn when it spans an invalid bracket, keeping the raw text and offsets", () => {
    const onText = vi.fn();
    const pronunciation: LinePronunciation = { id: "p", start: 0, end: 3, text: "あ[ソ", reading: "x" };
    render(withMode("tags", <Harness initial="あ[ソフト]い" pronunciations={[pronunciation]} onText={onText} />));
    expect(editor().querySelector("ruby")).toBeNull();
    expect(editorText(editor())).toBe("あ[ソフト]い");
    placeEditorSelection(editor(), 6);
    expect(selectionOffsets(editor())?.end).toBe(6);
    expect(onText).not.toHaveBeenCalled();
  });

  it("flags only the invalid-looking bracket next to a valid chip", () => {
    render(withMode("tags", <Harness initial="[sniffle]あ[ソフト]い" />));
    expect(chips()).toHaveLength(1);
    expect(Array.from(editor().querySelectorAll("[data-invalid]")).map((node) => node.textContent)).toEqual(["[ソフト]"]);
  });

  it("joins two adjacent chips as a display grouping and keeps each tag in the text", () => {
    render(withMode("tags", <Harness initial="[pause][sniffle]あ" />));
    expect(chips().map((chip) => chip.dataset.raw)).toEqual(["[pause]", "[sniffle]"]);
    expect(chips().map((chip) => chip.dataset.chain)).toEqual(["start", "end"]);
    expect(editorText(editor())).toBe("[pause][sniffle]あ");
  });

  it("does not group chips that have text between them", () => {
    render(withMode("tags", <Harness initial="[pause]あ[sniffle]" />));
    expect(chips().map((chip) => chip.dataset.chain)).toEqual([undefined, undefined]);
  });

  it("collapses three or more adjacent chips into A B＋n (no 「・」) with the full list on hover", () => {
    render(withMode("tags", <Harness initial="[pause][sniffle][yawning]" />));
    expect(chips()).toHaveLength(1);
    expect(chips()[0]).toHaveAttribute("data-raw", "[pause][sniffle][yawning]");
    expect(chips()[0]).toHaveTextContent("間 鼻をすする＋1");
    expect(chips()[0].getAttribute("data-scena-tooltip")).toBe("間  pause　鼻をすする  sniffle　あくび  yawning");
    expect(editorText(editor())).toBe("[pause][sniffle][yawning]");
  });

  it("renders a line made only of one tag", () => {
    render(withMode("tags", <Harness initial="[sniffle]" />));
    expect(chips()).toHaveLength(1);
    expect(editorText(editor())).toBe("[sniffle]");
  });

  it("dims an emoji in a v5 line and shows no chip for it", () => {
    render(withMode("tags", <Harness initial="😊こんにちは" />));
    expect(chips()).toHaveLength(0);
    expect(editor().querySelector(".line-foreign")).toHaveTextContent("😊");
    expect(editorText(editor())).toBe("😊こんにちは");
  });

  it("keeps a ruby word after a chip in raw coordinates", () => {
    const pronunciation: LinePronunciation = { id: "p", start: 5, end: 7, text: "漢字", reading: "かんじ" };
    render(withMode("tags", <Harness initial="[shy]漢字です" pronunciations={[pronunciation]} />));
    expect(editor().querySelector("ruby .ruby-base")).toHaveTextContent("漢字");
    expect(editorText(editor())).toBe("[shy]漢字です");
    placeEditorSelection(editor(), 5, 7);
    expect(selectionOffsets(editor())).toMatchObject({ start: 5, end: 7 });
  });

  it("copies the raw text including tags", () => {
    render(withMode("tags", <Harness initial="[shy]こんにちは" />));
    const range = document.createRange();
    range.selectNodeContents(editor());
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    const setData = vi.fn();
    fireEvent.copy(editor(), { clipboardData: { setData } });
    expect(setData).toHaveBeenCalledWith("text/plain", "[shy]こんにちは");
  });
});

describe("the same line in a v4.1 model", () => {
  it("shows no chip and dims the tag, leaving the stored text identical", () => {
    const onText = vi.fn();
    render(withMode("emoji", <Harness initial="[shy]こんにちは" onText={onText} />));
    expect(chips()).toHaveLength(0);
    expect(editor().querySelector(".line-foreign")).toHaveTextContent("[shy]");
    expect(editorText(editor())).toBe("[shy]こんにちは");
    expect(onText).not.toHaveBeenCalled();
  });

  it("dims scope markup and keeps a plain emoji undimmed", () => {
    render(withMode("emoji", <Harness initial="<soft>あ</soft>😊" />));
    expect(Array.from(editor().querySelectorAll(".line-foreign")).map((node) => node.textContent)).toEqual(["<soft>", "</soft>"]);
  });
});

describe("deleting a chip", () => {
  it("removes the whole tag with one Backspace right after it and restores it with one undo", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="あ[shy]こんにちは" onText={onText} />));
    placeEditorSelection(editor(), 6);
    fireEvent.keyDown(editor(), { key: "Backspace" });
    expect(onText).toHaveBeenLastCalledWith("あこんにちは");
    expect(golds()).toHaveLength(0);
    fireEvent.keyDown(editor(), { code: "KeyZ", key: "z", metaKey: true });
    expect(onText).toHaveBeenLastCalledWith("あ[shy]こんにちは");
    expect(golds()).toHaveLength(1);
  });

  it("removes the whole tag with Delete right before it", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="あ[shy]い" onText={onText} />));
    placeEditorSelection(editor(), 1);
    fireEvent.keyDown(editor(), { key: "Delete" });
    expect(onText).toHaveBeenLastCalledWith("あい");
  });

  it("removes only one tag of a joined pair", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="[calm][shy]あ" onText={onText} />));
    placeEditorSelection(editor(), 11);
    fireEvent.keyDown(editor(), { key: "Backspace" });
    expect(onText).toHaveBeenLastCalledWith("[calm]あ");
  });

  it("leaves ordinary Backspace to the browser", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="あい[shy]" onText={onText} />));
    placeEditorSelection(editor(), 1);
    const notPrevented = fireEvent.keyDown(editor(), { key: "Backspace" });
    expect(notPrevented).toBe(true);
    expect(onText).not.toHaveBeenCalled();
  });

  it("does not delete a chip during IME composition", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="[shy]あ" onText={onText} />));
    placeEditorSelection(editor(), 5);
    fireEvent.compositionStart(editor());
    fireEvent.keyDown(editor(), { key: "Backspace" });
    expect(onText).not.toHaveBeenCalled();
  });
});

describe("delivery tags in a v5 line", () => {
  const hoverOf = (element: HTMLElement) => element.getAttribute("data-scena-tooltip");

  it("draws a delivery tag as gold text with the raw tag as its atom", () => {
    render(withMode("tags", <Harness initial="[calm]こんにちは" />));
    expect(chips()).toHaveLength(0);
    expect(golds()).toHaveLength(1);
    expect(golds()[0]).toHaveTextContent("（落ち着いて）");
    expect(golds()[0]).toHaveAttribute("data-raw", "[calm]");
    expect(golds()[0]).toHaveAttribute("data-kind", "delivery");
    expect(golds()[0]).toHaveAttribute("contenteditable", "false");
    expect(hoverOf(golds()[0])).toBe("落ち着いて  calm");
    expect(editorText(editor())).toBe("[calm]こんにちは");
  });

  it("draws a variant as its own label", () => {
    render(withMode("tags", <Harness initial="[calm, measured narration]あ" />));
    expect(golds()[0]).toHaveTextContent("（ニュース原稿風）");
    expect(golds()[0]).toHaveAttribute("data-raw", "[calm, measured narration]");
  });

  it("joins the labels of a tag with an unknown part and keeps the unknown part as written", () => {
    render(withMode("tags", <Harness initial="[calm, foo bar]あ" />));
    expect(golds()[0]).toHaveTextContent("（落ち着いて）（foo bar）");
    expect(hoverOf(golds()[0])).toBe("落ち着いて　foo bar  calm, foo bar");
  });

  it("keeps a sound tag with a delivery part and a scope-free delivery with no known part as chips", () => {
    render(withMode("tags", <Harness initial="[soft breathy giggle]あ[angry shout]い" />));
    expect(golds()).toHaveLength(0);
    expect(chips().map((chip) => chip.dataset.raw)).toEqual(["[soft breathy giggle]", "[angry shout]"]);
  });

  it("draws each delivery tag of a run as gold text and collapses only the other tags", () => {
    render(withMode("tags", <Harness initial="[calm][delighted][sniffle][pause][yawning]あ" />));
    expect(golds().map((gold) => gold.dataset.raw)).toEqual(["[calm]", "[delighted]"]);
    expect(chips()).toHaveLength(1);
    expect(chips()[0]).toHaveAttribute("data-raw", "[sniffle][pause][yawning]");
    expect(chips()[0]).toHaveTextContent("鼻をすする 間＋1");
    expect(editorText(editor())).toBe("[calm][delighted][sniffle][pause][yawning]あ");
  });

  it("chains two non-delivery tags that sit next to a gold tag", () => {
    render(withMode("tags", <Harness initial="[calm][sniffle][pause]あ" />));
    expect(golds()).toHaveLength(1);
    expect(chips().map((chip) => chip.dataset.chain)).toEqual(["start", "end"]);
  });

  it("removes a gold tag next to text with one Backspace and one undo restores it, also over a whole selection", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="あ[calm, measured narration]い" onText={onText} />));
    placeEditorSelection(editor(), 27);
    fireEvent.keyDown(editor(), { key: "Backspace" });
    expect(onText).toHaveBeenLastCalledWith("あい");
    fireEvent.keyDown(editor(), { code: "KeyZ", key: "z", metaKey: true });
    expect(onText).toHaveBeenLastCalledWith("あ[calm, measured narration]い");
    expect(golds()).toHaveLength(1);
    placeEditorSelection(editor(), 0, 28);
    editor().dispatchEvent(new InputEvent("beforeinput", { inputType: "deleteContentBackward", cancelable: true, bubbles: true }));
    expect(onText).toHaveBeenLastCalledWith("");
  });

  it("keeps the text of an IME composition next to a gold tag", () => {
    const onText = vi.fn();
    render(withMode("tags", <Harness initial="[calm]あ" onText={onText} />));
    placeEditorSelection(editor(), 6);
    fireEvent.compositionStart(editor());
    fireEvent.keyDown(editor(), { key: "Backspace" });
    expect(onText).not.toHaveBeenCalled();
    expect(editorText(editor())).toBe("[calm]あ");
  });

  it("keeps a ruby word after a gold tag in raw coordinates", () => {
    const pronunciation: LinePronunciation = { id: "p", start: 6, end: 8, text: "漢字", reading: "かんじ" };
    render(withMode("tags", <Harness initial="[calm]漢字です" pronunciations={[pronunciation]} />));
    expect(editor().querySelector("ruby .ruby-base")).toHaveTextContent("漢字");
    placeEditorSelection(editor(), 6, 8);
    expect(selectionOffsets(editor())).toMatchObject({ start: 6, end: 8 });
  });

  it("copies the raw tag", () => {
    render(withMode("tags", <Harness initial="[calm]こんにちは" />));
    const range = document.createRange();
    range.selectNodeContents(editor());
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    const setData = vi.fn();
    fireEvent.copy(editor(), { clipboardData: { setData } });
    expect(setData).toHaveBeenCalledWith("text/plain", "[calm]こんにちは");
  });
});
