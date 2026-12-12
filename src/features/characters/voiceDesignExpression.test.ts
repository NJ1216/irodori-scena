import { describe, expect, it } from "vitest";
import { parseAnnotations } from "../expression/parseAnnotations";
import { V41_EMOTION_TEXTS, V5_EMOTION_TEXTS, defaultEmotionTexts, switchEmotionDefaults, voiceCaptionScaleDefault } from "./voiceDesignExpression";

describe("voiceDesignExpression", () => {
  it("keeps the v4.1 emotion lines exactly as they were", () => {
    expect(V41_EMOTION_TEXTS).toEqual({
      normal: "今日は穏やかに話せて、うれしいです。",
      joy: "わあ、😆本当に😊うれしいです！",
      anger: "もう、😠本当に💥見過ごせません。",
      sorrow: "🥺少しだけ、😭寂しくなりました。",
      delight: "やった、😆😊素敵な時間ですね。",
    });
    expect(defaultEmotionTexts("emoji")).toEqual(V41_EMOTION_TEXTS);
  });

  it("uses the tag emotion lines on v5", () => {
    expect(V5_EMOTION_TEXTS).toEqual({
      normal: "今日は穏やかに話せて、うれしいです。",
      joy: "[delighted, bright]わあ、本当にうれしいです！[soft breathy giggle]やったあ！",
      anger: "[angry, forceful]もう、本当に見過ごせません。[sharp gasp]どうして！",
      sorrow: "[sorrowful, tearful]少しだけ、[sniffle]寂しくなりました。",
      delight: "[cheerful, animated]やった、[soft breathy giggle]素敵な時間ですね。",
    });
    expect(defaultEmotionTexts("tags")).toEqual(V5_EMOTION_TEXTS);
  });

  it("writes every v5 emotion line in tags the editor parses as whole tags, within the 240-character limit", () => {
    for (const text of Object.values(V5_EMOTION_TEXTS)) {
      const spans = parseAnnotations(text, "tags");
      expect(spans.some((span) => span.kind === "foreign")).toBe(false);
      const tags = spans.filter((span) => span.kind === "tag").map((span) => (span.kind === "tag" ? span.tag : ""));
      expect(tags.length).toBe((text.match(/\[/g) ?? []).length);
      expect(text.length).toBeLessThanOrEqual(240);
    }
    expect(parseAnnotations(V5_EMOTION_TEXTS.joy, "tags")[0]).toMatchObject({ kind: "tag", tag: "delighted, bright", valid: true });
  });

  it("swaps only the lines that are still the other generation's default", () => {
    const edited = { ...V41_EMOTION_TEXTS, joy: "自分で書いた台詞" };
    const next = switchEmotionDefaults(edited, "tags");
    expect(next.joy).toBe("自分で書いた台詞");
    expect(next.anger).toBe(V5_EMOTION_TEXTS.anger);
    expect(switchEmotionDefaults(next, "emoji").anger).toBe(V41_EMOTION_TEXTS.anger);
    expect(switchEmotionDefaults(next, "emoji").joy).toBe("自分で書いた台詞");
  });

  it("returns the same object when nothing changes", () => {
    const current = defaultEmotionTexts("emoji");
    expect(switchEmotionDefaults(current, "emoji")).toBe(current);
  });

  it("reads the voice caption scale default, else 3", () => {
    expect(voiceCaptionScaleDefault([{ key: "voiceCaptionCfg", default: 4, scope: "voiceDesign" }])).toBe(4);
    expect(voiceCaptionScaleDefault([{ key: "textCfg", default: 3, scope: "line" }])).toBe(3);
  });
});
