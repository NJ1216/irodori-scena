import { useState } from "react";
import type { VoiceDesignEmotion } from "../../types";
import type { CandidateGenerationOptions, VoiceDesign } from "./voiceDesign";
import { reportCharacterMemoLimit } from "./characterMemo";
import { defaultEmotionTexts, switchEmotionDefaults } from "./voiceDesignExpression";

/** The scales an emotion request carries (see the controller: they follow the generation). */
export type EmotionGenerationSettings = Omit<CandidateGenerationOptions, "kind" | "emotion" | "referenceCandidateId" | "voiceDesign">;

const emotionKeys: VoiceDesignEmotion[] = ["normal", "joy", "anger", "sorrow", "delight"];

export function useVoiceDesignFlow({
  onGenerateCandidates,
  onSaveVoiceDesign,
  onInvalid,
  expressionControl = "emoji",
}: {
  /** The selected model's expression control; the default emotion lines follow it. */
  expressionControl?: "emoji" | "tags";
  onGenerateCandidates: (keywords: string, count: number, text: string, options: CandidateGenerationOptions) => Promise<boolean>;
  onSaveVoiceDesign: (payload: { baselineCandidateId: string; emotionCandidateIds: Partial<Record<VoiceDesignEmotion, string>>; name: string; profile: string; voiceKeywords: string; voiceDesign: VoiceDesign; characterId?: string }) => Promise<boolean>;
  /** Reports a failed input check inline in the dialog; a field names the control at fault. */
  onInvalid: (message: string, field?: string) => void;
}) {
  const [emotionTexts, setEmotionTexts] = useState(() => defaultEmotionTexts(expressionControl));
  // A model switch swaps only the lines the author has not edited (adjusting state while rendering, not in an effect).
  const [seededControl, setSeededControl] = useState(expressionControl);
  if (seededControl !== expressionControl) {
    setSeededControl(expressionControl);
    setEmotionTexts((current) => switchEmotionDefaults(current, expressionControl));
  }
  const [suggestedEmotionTexts, setSuggestedEmotionTexts] = useState<Set<VoiceDesignEmotion>>(new Set());
  const [baselineCandidateId, setBaselineCandidateId] = useState<string | null>(null);
  const [emotionCandidateIds, setEmotionCandidateIds] = useState<Partial<Record<VoiceDesignEmotion, string>>>({});
  const [includeEmotions, setIncludeEmotions] = useState(false);
  function resetVoiceDesignSession() {
    setBaselineCandidateId(null);
    setEmotionCandidateIds({});
    setIncludeEmotions(false);
    setSuggestedEmotionTexts(new Set());
  }
  async function generateEmotion(emotion: VoiceDesignEmotion, keywords: string, voiceDesign: VoiceDesign, count: number, settings: EmotionGenerationSettings) {
    if (!baselineCandidateId) return onInvalid("先に基準ボイスを選んでください。");
    if (!emotionTexts[emotion].trim()) return onInvalid("感情用の台詞を入力してください。", `emotion-${emotion}`);
    await onGenerateCandidates(keywords, count, emotionTexts[emotion], {
      kind: "emotion",
      emotion,
      referenceCandidateId: baselineCandidateId,
      voiceDesign,
      ...settings,
    });
  }
  const hasSelectedEmotion = emotionKeys.some((emotion) => Boolean(emotionCandidateIds[emotion]));
  const canSaveVoiceDesign = Boolean(baselineCandidateId) && (!includeEmotions || emotionKeys.every((emotion) => Boolean(emotionCandidateIds[emotion])));
  const canReplaceVoiceDesign = Boolean(baselineCandidateId) && (!includeEmotions || hasSelectedEmotion);
  async function saveDesignedVoice(values: { name: string; profile: string; voiceKeywords: string; voiceDesign: VoiceDesign; characterId?: string }) {
    if (!values.characterId && !values.name.trim()) {
      onInvalid("キャスト名は必須です。", "castName");
      return false;
    }
    if (reportCharacterMemoLimit(values.profile, onInvalid, "profile")) return false;
    const canCommit = values.characterId ? canReplaceVoiceDesign : canSaveVoiceDesign;
    if (!baselineCandidateId || !canCommit) {
      onInvalid(values.characterId ? "感情参照を追加する場合は、感情クリップを1つ以上選んでください。" : "感情を追加する場合は、5種類すべての感情クリップを選んでください。");
      return false;
    }
    return onSaveVoiceDesign({
      baselineCandidateId,
      emotionCandidateIds: includeEmotions ? emotionCandidateIds : {},
      ...values,
    });
  }
  return {
    emotionTexts,
    setEmotionTexts,
    suggestedEmotionTexts,
    setSuggestedEmotionTexts,
    baselineCandidateId,
    setBaselineCandidateId,
    emotionCandidateIds,
    setEmotionCandidateIds,
    includeEmotions,
    setIncludeEmotions,
    resetVoiceDesignSession,
    generateEmotion,
    saveDesignedVoice,
    canSaveVoiceDesign,
    canReplaceVoiceDesign,
  };
}
