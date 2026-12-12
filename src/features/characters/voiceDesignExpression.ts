import type { VoiceDesignEmotion } from "../../types";
import type { CfgScale } from "../shared/ModelCapabilitiesContext";

type EmotionTexts = Record<VoiceDesignEmotion, string>;
type ExpressionControl = "emoji" | "tags";

export const V41_EMOTION_TEXTS: EmotionTexts = {
  normal: "今日は穏やかに話せて、うれしいです。",
  joy: "わあ、😆本当に😊うれしいです！",
  anger: "もう、😠本当に💥見過ごせません。",
  sorrow: "🥺少しだけ、😭寂しくなりました。",
  delight: "やった、😆😊素敵な時間ですね。",
};

export const V5_EMOTION_TEXTS: EmotionTexts = {
  normal: "今日は穏やかに話せて、うれしいです。",
  joy: "[delighted, bright]わあ、本当にうれしいです！[soft breathy giggle]やったあ！",
  anger: "[angry, forceful]もう、本当に見過ごせません。[sharp gasp]どうして！",
  sorrow: "[sorrowful, tearful]少しだけ、[sniffle]寂しくなりました。",
  delight: "[cheerful, animated]やった、[soft breathy giggle]素敵な時間ですね。",
};

export const defaultEmotionTexts = (control: ExpressionControl): EmotionTexts => (control === "tags" ? V5_EMOTION_TEXTS : V41_EMOTION_TEXTS);

/** Swap only the lines the author has not edited (still equal to the other generation's default). */
export function switchEmotionDefaults(current: EmotionTexts, control: ExpressionControl): EmotionTexts {
  const from = defaultEmotionTexts(control === "tags" ? "emoji" : "tags");
  const to = defaultEmotionTexts(control);
  let changed = false;
  const next = { ...current };
  for (const emotion of Object.keys(to) as VoiceDesignEmotion[]) {
    if (current[emotion] !== from[emotion] || from[emotion] === to[emotion]) continue;
    next[emotion] = to[emotion];
    changed = true;
  }
  return changed ? next : current;
}

/** The default of the voice caption scale on v5 (the 「声の指定への追従」 slider); 3 when the model lists none. */
export const voiceCaptionScaleDefault = (cfgScales: CfgScale[]): number => scaleDefault(cfgScales, "voiceCaptionCfg", 3);

/** The model's default of one scale, or the given fallback when it lists none. */
export const scaleDefault = (cfgScales: CfgScale[], key: string, fallback: number): number => cfgScales.find((scale) => scale.key === key)?.default ?? fallback;
