import { describe, expect, it } from "vitest";
import { insertTagText, tagAlreadyAt, wrapScope } from "./expressionInsert";

describe("insertTagText", () => {
  it("brackets the tag", () => expect(insertTagText("soft exhale")).toBe("[soft exhale]"));
});

describe("wrapScope", () => {
  it("wraps a selection", () => {
    expect(wrapScope("あいう", 1, 2, "whisper")).toEqual({
      text: "あ<whisper>い</whisper>う",
      selStart: 10,
      selEnd: 11,
    });
  });
  it("places the caret between tags for an empty selection", () => {
    expect(wrapScope("あい", 1, 1, "soft")).toEqual({ text: "あ<soft></soft>い", selStart: 7, selEnd: 7 });
  });
  it("handles start and end of text", () => {
    expect(wrapScope("あ", 0, 1, "fast")).toEqual({ text: "<fast>あ</fast>", selStart: 6, selEnd: 7 });
    expect(wrapScope("あ", 1, 1, "fast")).toEqual({ text: "あ<fast></fast>", selStart: 7, selEnd: 7 });
  });
  it("refuses the same scope inside itself but nests others", () => {
    const t = "<soft>あい</soft>";
    expect(wrapScope(t, 7, 8, "soft")).toEqual({ refused: "nested-same" });
    expect(wrapScope(t, 7, 8, "fast")).toEqual({ text: "<soft>あ<fast>い</fast></soft>", selStart: 13, selEnd: 14 });
  });
  it("allows the same scope outside an existing pair", () => {
    // "<soft>あ</soft>い": open 0-6, あ 6-7, close 7-14, い 14-15.
    expect(wrapScope("<soft>あ</soft>い", 14, 15, "soft")).toEqual({ text: "<soft>あ</soft><soft>い</soft>", selStart: 20, selEnd: 21 });
  });
  it("refuses to wrap around or across a pair of the same scope", () => {
    expect(wrapScope("<soft>あ</soft>い", 0, 15, "soft")).toEqual({ refused: "nested-same" });
    expect(wrapScope("<soft>あ</soft>い", 3, 15, "soft")).toEqual({ refused: "nested-same" });
  });
  it("does not split surrogate pairs", () => {
    expect(wrapScope("😀", 1, 1, "soft")).toEqual({ text: "<soft></soft>😀", selStart: 6, selEnd: 6 });
    expect(wrapScope("😀", 0, 1, "soft")).toEqual({ text: "<soft>😀</soft>", selStart: 6, selEnd: 8 });
  });
});

describe("wrapScope with existing tags", () => {
  // "<soft>あ</soft>い": open 0-6, あ 6-7, close 7-14, い 14-15.
  const t = "<soft>あ</soft>い";
  it("moves a caret inside a tag to the end of that tag", () => {
    expect(wrapScope(t, 3, 3, "fast")).toEqual({ text: "<soft><fast></fast>あ</soft>い", selStart: 12, selEnd: 12 });
    expect(wrapScope(t, 10, 10, "fast")).toEqual({ text: "<soft>あ</soft><fast></fast>い", selStart: 20, selEnd: 20 });
  });
  it("snaps a selection that starts inside an opening tag outward and keeps pairs whole", () => {
    expect(wrapScope(t, 3, 7, "fast")).toEqual({ text: "<fast><soft>あ</soft></fast>い", selStart: 6, selEnd: 20 });
  });
  it("snaps a selection that ends inside a closing tag and pulls in the opener", () => {
    expect(wrapScope(t, 6, 10, "fast")).toEqual({ text: "<fast><soft>あ</soft></fast>い", selStart: 6, selEnd: 20 });
  });
  it("pulls in the opener when only the closing tag is selected", () => {
    expect(wrapScope(t, 7, 15, "fast")).toEqual({ text: "<fast><soft>あ</soft>い</fast>", selStart: 6, selEnd: 21 });
  });
  it("never splits a free tag", () => {
    const f = "あ[soft breathy giggle]い"; // tag spans 1-22
    expect(wrapScope(f, 10, 24, "slow")).toEqual({ text: "あ<slow>[soft breathy giggle]い</slow>", selStart: 7, selEnd: 29 });
    expect(wrapScope(f, 0, 5, "slow")).toEqual({ text: "<slow>あ[soft breathy giggle]</slow>い", selStart: 6, selEnd: 28 });
    expect(wrapScope(f, 5, 5, "slow")).toEqual({ text: "あ[soft breathy giggle]<slow></slow>い", selStart: 28, selEnd: 28 });
  });
  it("always returns balanced scope markup", () => {
    for (let s = 0; s <= t.length; s += 1) {
      for (let e = s; e <= t.length; e += 1) {
        const r = wrapScope(t, s, e, "fast");
        if ("refused" in r) continue;
        expect(r.text.replace(/<\/?(soft|fast)>/g, "")).toBe("あい");
        const opens = (r.text.match(/<(soft|fast)>/g) ?? []).length;
        const closes = (r.text.match(/<\/(soft|fast)>/g) ?? []).length;
        expect(opens).toBe(closes);
        expect(r.text.indexOf("</soft>")).toBeGreaterThan(r.text.indexOf("<soft>"));
      }
    }
  });
});

describe("tagAlreadyAt", () => {
  it("finds the same tag in the run touching the position on either side", () => {
    expect(tagAlreadyAt("あ[calm][deadpan]い", 7, "[calm]")).toBe(true);
    expect(tagAlreadyAt("あ[calm][deadpan]い", 7, "[deadpan]")).toBe(true);
    expect(tagAlreadyAt("あ[calm][deadpan]い", 1, "[deadpan]")).toBe(true);
    expect(tagAlreadyAt("あ[calm][deadpan]い", 16, "[calm]")).toBe(true);
  });
  it("lets a different tag in, and keeps a tag separated by text as another event", () => {
    expect(tagAlreadyAt("あ[calm]い", 7, "[deadpan]")).toBe(false);
    expect(tagAlreadyAt("[calm]あい", 7, "[calm]")).toBe(false);
    expect(tagAlreadyAt("[calm]あい", 0, "[calm]")).toBe(true);
  });
  it("ignores spaces around commas and does not take a scope name for a tag", () => {
    expect(tagAlreadyAt("[calm,deadpan]", 14, "[calm, deadpan]")).toBe(true);
    expect(tagAlreadyAt("<soft>あ", 6, "[soft]")).toBe(false);
  });
  it("passes through scope markers at the same position", () => {
    expect(tagAlreadyAt("あ[calm]<whisper>[calm]いう", 7, "[calm]")).toBe(true);
    expect(tagAlreadyAt("あ[calm]<whisper>いう", 16, "[calm]")).toBe(true);
    expect(tagAlreadyAt("あ[calm]<whisper>いう", 16, "[deadpan]")).toBe(false);
  });
});
