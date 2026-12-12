import { describe, expect, it } from "vitest";
import { IRODORI_EMOJI_PALETTE } from "../shared/studio-utils";
import { parseAnnotations, scopeRanges } from "./parseAnnotations";

const kinds = (text: string, mode: "emoji" | "tags" = "tags") => parseAnnotations(text, mode).map((s) => [s.kind, text.slice(s.start, s.end)]);
const ZWJ = String.fromCodePoint(0x200d);

describe("parseAnnotations", () => {
  it("reads a comma variant tag as one tag span with its entry", () => {
    const spans = parseAnnotations("[calm, measured narration]こんにちは", "tags");
    expect(spans[0]).toMatchObject({ kind: "tag", tag: "calm, measured narration", start: 0, end: 26, valid: true });
    expect(spans[0].kind === "tag" && spans[0].entry?.label).toBe("ニュース原稿風");
    const variant = parseAnnotations("[cheerful, animated]", "tags")[0];
    expect(variant.kind === "tag" && variant.entry).toMatchObject({ label: "元気に", parentTag: "cheerful", colorKey: "cheerful" });
  });

  it("splits a tag and text", () => {
    const spans = parseAnnotations("[shy]こんにちは", "tags");
    expect(spans).toHaveLength(2);
    expect(spans[0]).toMatchObject({ kind: "tag", tag: "shy", valid: true, start: 0, end: 5 });
    expect(spans[0].kind === "tag" && spans[0].entry?.label).toBe("照れて");
    expect(spans[1]).toEqual({ kind: "text", start: 5, end: 10 });
  });

  it("parses chained tags", () => {
    expect(kinds("[calm][shy]")).toEqual([
      ["tag", "[calm]"],
      ["tag", "[shy]"],
    ]);
  });

  it("accepts a multi-word catalog tag and an unknown free tag", () => {
    const [sound] = parseAnnotations("[soft breathy giggle]", "tags");
    expect(sound).toMatchObject({ kind: "tag", valid: true, end: 21 });
    expect(sound.kind === "tag" && sound.entry?.kind).toBe("sound");
    const [free] = parseAnnotations("[unknown tag]", "tags");
    expect(free).toMatchObject({ kind: "tag", valid: true });
    expect(free.kind === "tag" && free.entry).toBeUndefined();
  });

  it("keeps brackets that are not free tags as text", () => {
    expect(kinds("[ソフト]あ[A]")).toEqual([["text", "[ソフト]あ[A]"]]);
  });

  it("marks emoji foreign in tags mode and tags foreign in emoji mode", () => {
    expect(kinds("😊[shy]あ")).toEqual([
      ["foreign", "😊"],
      ["tag", "[shy]"],
      ["text", "あ"],
    ]);
    expect(kinds("😊[shy]あ", "emoji")).toEqual([
      ["text", "😊"],
      ["foreign", "[shy]"],
      ["text", "あ"],
    ]);
    expect(kinds("<soft>あ</soft>", "emoji")).toEqual([
      ["foreign", "<soft>"],
      ["text", "あ"],
      ["foreign", "</soft>"],
    ]);
  });

  it("marks every palette emoji foreign in tags mode and none in emoji mode", () => {
    for (const [emoji] of IRODORI_EMOJI_PALETTE) {
      const text = `あ${emoji}い`;
      expect(
        parseAnnotations(text, "tags").some((s) => s.kind === "foreign" && text.slice(s.start, s.end).includes(emoji)),
        emoji,
      ).toBe(true);
      expect(
        parseAnnotations(text, "emoji").some((s) => s.kind === "foreign"),
        emoji,
      ).toBe(false);
    }
  });

  it("treats a ZWJ emoji sequence as one foreign span with surrogate offsets", () => {
    const family = ["👨", "👩", "👧"].join(ZWJ);
    const text = "あ" + family + "い";
    const spans = parseAnnotations(text, "tags");
    expect(spans.map((s) => s.kind)).toEqual(["text", "foreign", "text"]);
    expect(text.slice(spans[1].start, spans[1].end)).toBe(family);
  });

  it("computes nested scope ranges", () => {
    const text = "<whisper>あ<fast>い</fast>う</whisper>";
    const ranges = scopeRanges(parseAnnotations(text, "tags"), text.length);
    expect(ranges).toEqual([
      { scope: "whisper", open: 0, close: 25, innerStart: 9, innerEnd: 25 },
      { scope: "fast", open: 10, close: 17, innerStart: 16, innerEnd: 17 },
    ]);
  });

  it("leaves an unclosed open to the end and ignores a stray close", () => {
    const text = "<soft>あい";
    expect(scopeRanges(parseAnnotations(text, "tags"), text.length)).toEqual([{ scope: "soft", open: 0, close: null, innerStart: 6, innerEnd: 8 }]);
    const stray = "あ</soft>";
    const spans = parseAnnotations(stray, "tags");
    expect(spans[1]).toMatchObject({ kind: "scopeClose", scope: "soft" });
    expect(scopeRanges(spans, stray.length)).toEqual([]);
  });

  it("handles empty and tag-only text", () => {
    expect(parseAnnotations("", "tags")).toEqual([]);
    expect(kinds("[shy][calm]")).toEqual([
      ["tag", "[shy]"],
      ["tag", "[calm]"],
    ]);
  });

  it("tiles the whole text", () => {
    for (const text of ["", "あ", "[shy]あ😊<soft>い</soft>[x", "<<soft>>[[calm]]👍🏽a" + ZWJ, "𠮷[ソフト]</stress><stress>"]) {
      for (const mode of ["emoji", "tags"] as const) {
        let cursor = 0;
        for (const span of parseAnnotations(text, mode)) {
          expect(span.start).toBe(cursor);
          expect(span.end).toBeGreaterThan(span.start);
          cursor = span.end;
        }
        expect(cursor).toBe(text.length);
      }
    }
  });
});
