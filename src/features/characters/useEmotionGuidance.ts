import { useState } from "react";

/** Step-3 guidance on v5, the former fixed values (mirrors EMOTION_GUIDANCE on the server). */
const V5_EMOTION_GUIDANCE = { voiceCfg: 3, styleCfg: 6, tagCfg: 6 } as const;

type GuidanceKey = keyof typeof V5_EMOTION_GUIDANCE;
type Draft = { scope: string; values: Partial<Record<GuidanceKey, number>> };

/**
 * The step-3 sliders. Their defaults follow the selected baseline: v5 starts at the fixed guidance, v4.1 at the
 * baseline's stored 基準ボイスへの追従 (so an untouched request sends what it sent before). Choosing another
 * baseline, or switching generation, drops the moved values.
 */
export function useEmotionGuidance({ baselineId, tags, baselineVoiceCfg, fallbackVoiceCfg }: { baselineId: string | null; tags: boolean; baselineVoiceCfg?: number; fallbackVoiceCfg: number }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const scope = `${baselineId ?? ""}|${tags ? "tags" : "emoji"}`;
  const moved = draft?.scope === scope ? draft.values : {};
  const defaults = tags ? V5_EMOTION_GUIDANCE : { voiceCfg: baselineVoiceCfg ?? fallbackVoiceCfg, styleCfg: V5_EMOTION_GUIDANCE.styleCfg, tagCfg: V5_EMOTION_GUIDANCE.tagCfg };
  const values = { ...defaults, ...moved };
  const set = (key: GuidanceKey) => (value: number) => setDraft({ scope, values: { ...moved, [key]: value } });
  return { emotionVoiceCfg: values.voiceCfg, emotionStyleCfg: values.styleCfg, emotionTagCfg: values.tagCfg, setEmotionVoiceCfg: set("voiceCfg"), setEmotionStyleCfg: set("styleCfg"), setEmotionTagCfg: set("tagCfg") };
}
