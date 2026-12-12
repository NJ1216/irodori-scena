import { describe, expect, it } from "vitest";
import { adjustCaret, applyEdits, renameEdits, scopeAround, unwrapEdits } from "./scopeNameEdit";

const caretAfter = (text: string, marker: string) => text.indexOf(marker) + marker.length;

describe("scopeAround", () => {
  it("finds the band that holds the caret, including both inner edges", () => {
    const text = "あ<soft>いう</soft>え";
    const inner = text.indexOf("い");
    expect(scopeAround(text, inner)?.range.scope).toBe("soft");
    expect(scopeAround(text, inner + 2)?.range.scope).toBe("soft");
    expect(scopeAround(text, inner - 1)).toBeNull();
    expect(scopeAround(text, text.indexOf("</soft>") + 7)).toBeNull();
  });

  it("picks the innermost band and reports its index among the openings", () => {
    const text = "<whisper>あ<fast>い</fast>う</whisper>";
    const found = scopeAround(text, text.indexOf("い") + 1)!;
    expect(found.range.scope).toBe("fast");
    expect(found.index).toBe(1);
  });

  it("finds an empty pair and an unclosed band", () => {
    expect(scopeAround("<soft></soft>", caretAfter("<soft></soft>", "<soft>"))?.range.scope).toBe("soft");
    expect(scopeAround("あ<slow>いう", 8)?.range.close).toBeNull();
  });
});

describe("unwrapEdits", () => {
  it("removes both markers and keeps the text", () => {
    const text = "あ<soft>いう</soft>え";
    const found = scopeAround(text, 8)!;
    expect(applyEdits(text, unwrapEdits(found.range))).toBe("あいうえ");
  });

  it("removes only the opening marker of an unclosed band", () => {
    const text = "あ<slow>いう";
    expect(applyEdits(text, unwrapEdits(scopeAround(text, 8)!.range))).toBe("あいう");
  });
});

describe("renameEdits", () => {
  it("rewrites both marker names and leaves everything else", () => {
    const text = "あ<soft>い[calm]う</soft>え";
    const found = scopeAround(text, 9)!;
    expect(applyEdits(text, renameEdits(text, found.range, "whisper")!)).toBe("あ<whisper>い[calm]う</whisper>え");
  });

  it("refuses a name that would nest inside or around the same scope", () => {
    const outer = "<soft>あ<slow>い</slow>う</soft>";
    expect(renameEdits(outer, scopeAround(outer, outer.indexOf("い") + 1)!.range, "soft")).toBeNull();
    const around = "<slow>あ<soft>い</soft>う</slow>";
    expect(renameEdits(around, scopeAround(around, 7)!.range, "soft")).toBeNull();
  });

  it("refuses when crossing bands would end up nested after the rename", () => {
    const text = "<soft>あ<slow>い</soft>う</slow>";
    expect(renameEdits(text, scopeAround(text, 7)!.range, "slow")).toBeNull();
  });

  it("allows a name that is only used by a separate, disjoint band", () => {
    const text = "<soft>あ</soft>い<whisper>う</whisper>";
    const found = scopeAround(text, 7)!;
    expect(applyEdits(text, renameEdits(text, found.range, "whisper")!)).toBe("<whisper>あ</whisper>い<whisper>う</whisper>");
  });

  it("refuses the name it already has", () => {
    const text = "<soft>あ</soft>";
    expect(renameEdits(text, scopeAround(text, 7)!.range, "soft")).toBeNull();
  });

  it("renames the opening marker of an unclosed band", () => {
    const text = "あ<slow>いう";
    expect(applyEdits(text, renameEdits(text, scopeAround(text, 8)!.range, "fast")!)).toBe("あ<fast>いう");
  });
});

describe("adjustCaret", () => {
  it("moves the caret by the length change of every edit before it", () => {
    const text = "あ<soft>いう</soft>え";
    const found = scopeAround(text, 9)!;
    const edits = renameEdits(text, found.range, "whisper")!;
    expect(adjustCaret(9, edits)).toBe(9 + 3);
    const unwrap = unwrapEdits(found.range);
    expect(adjustCaret(9, unwrap)).toBe(9 - "<soft>".length);
  });
});
