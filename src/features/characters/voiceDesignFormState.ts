import { useState } from "react";
import type { Character, VoiceDesignEmotion } from "../../types";
import type { CharactersViewModelProps } from "./charactersViewModelTypes";
import type { VoiceDesignSuggestedField } from "./VoiceDesignForm";
import { removeSelectRestatements } from "./voiceDesignRestatement";
import { emptyVoiceDesign, hasVoiceDesignInput, normalizeVoiceDesign, voiceDesignKeywords, type CandidateGenerationOptions, type VoiceDesign } from "./voiceDesign";

/** The first failed baseline check and the field it belongs to; no field means the check spans the whole voice form. */
export const baselineInputError = (design: VoiceDesign, sampleText: string, tags = false): { message: string; field?: "sampleText" | "notes" | "styleNotes" } | null =>
  !hasVoiceDesignInput(design)
    ? { message: "声の条件を1項目以上入力してください。" }
    : !sampleText.trim()
      ? { message: "候補を聞き比べるサンプル台詞を入力してください。", field: "sampleText" }
      : design.notes.length > 600
        ? { message: tags ? "声の特徴の追加要望は600文字以内で入力してください。" : "追加要望・備考は600文字以内で入力してください。", field: "notes" }
        : (design.styleNotes ?? "").length > 600
          ? { message: "話しぶりの追加要望は600文字以内で入力してください。", field: "styleNotes" }
          : null;
/** The form's selects as the suggestion request carries them (v5 prompt only); unset selects are left out. */
export const currentSelectsPayload = (design: VoiceDesign) => ({
  ...(design.age ? { age: design.age } : {}),
  ...(design.gender ? { gender: design.gender } : {}),
  ...(design.pitch ? { pitch: design.pitch } : {}),
  ...(design.qualities.length ? { qualities: design.qualities } : {}),
  ...(design.style ? { style: design.style } : {}),
});

/**
 * Merges an AI proposal into the form. A field is replaced when it is empty or still AI-suggested
 * (`aiFields`, i.e. not edited by the user since). User-edited fields are kept, and a field the
 * proposal leaves empty keeps its current value. `applied` lists the fields the proposal changed.
 */
export function mergeVoiceDesignSuggestion(current: VoiceDesign, proposal: VoiceDesign, aiFields: ReadonlySet<VoiceDesignSuggestedField>) {
  const next = { ...current };
  const applied = new Set<VoiceDesignSuggestedField>();
  const replaceable = (key: VoiceDesignSuggestedField, empty: boolean) => empty || aiFields.has(key);
  for (const key of ["age", "gender", "pitch", "style"] as const)
    if (proposal[key] && replaceable(key, !current[key])) {
      next[key] = proposal[key];
      applied.add(key);
    }
  if (proposal.qualities.length && replaceable("qualities", !current.qualities.length)) {
    next.qualities = proposal.qualities;
    applied.add("qualities");
  }
  // Free fields are judged after the selects are merged: text that only restates the final selects is dropped, and a
  // proposal left empty by that counts as not proposed (the current value and its marker stay).
  const notes = removeSelectRestatements(proposal.notes, next);
  if (notes.trim() && replaceable("notes", !current.notes.trim())) {
    next.notes = notes;
    applied.add("notes");
  }
  const styleNotes = removeSelectRestatements(proposal.styleNotes ?? "", next);
  if (styleNotes.trim() && replaceable("styleNotes", !current.styleNotes?.trim())) {
    next.styleNotes = styleNotes;
    applied.add("styleNotes");
  }
  return { next, applied };
}
export const voiceSuggestionInputError = (keywords: string, model: string): { message: string; field?: "sourceKeywords" } | null => (!keywords.trim() ? { message: "元になるキーワードを入力してください。", field: "sourceKeywords" } : !model.trim() ? { message: "設定ページで既定のLLMモデルを選択してください。" } : null);
type VoiceDesignSuggestionResult = { voiceDesign?: Parameters<typeof normalizeVoiceDesign>[0]; baselineText?: string | null; emotionTexts: Partial<Record<VoiceDesignEmotion, string>> };
/** Fills empty and still-AI-suggested voice fields from the AI proposal (user-edited fields stay) and replaces the audition lines it returned. */
export function applyVoiceDesignSuggestion(
  result: VoiceDesignSuggestionResult,
  form: ReturnType<typeof useVoiceDesignFormState>,
  setSampleText: (value: string) => void,
  flow: { setEmotionTexts: React.Dispatch<React.SetStateAction<Record<VoiceDesignEmotion, string>>>; setSuggestedEmotionTexts: (value: Set<VoiceDesignEmotion>) => void },
) {
  const { next, applied } = mergeVoiceDesignSuggestion(form.voiceDesignValue, normalizeVoiceDesign(result.voiceDesign), form.voiceDesignSuggestedFields);
  form.setVoiceDesignValue(next);
  form.setVoiceDesignSuggestedFields((current) => new Set([...current, ...applied]));
  if (result.baselineText) {
    setSampleText(result.baselineText);
    form.setSampleTextSuggested(true);
  }
  flow.setEmotionTexts((current) => ({ ...current, ...result.emotionTexts }));
  flow.setSuggestedEmotionTexts(new Set(Object.keys(result.emotionTexts) as VoiceDesignEmotion[]));
}
export function initializeVoiceDesignForm(
  character: Character | null,
  setTarget: (value: Character | null) => void,
  setDesign: (value: VoiceDesign) => void,
  setSource: (value: string) => void,
  setSuggested: (value: Set<VoiceDesignSuggestedField>) => void,
  setSampleSuggested: (value: boolean) => void,
  setSampleText?: (value: string) => void,
) {
  if (character) setSampleText?.(character.sampleText?.trim() || "こんにちは。私はあなたの物語に寄り添うために、ここにいます。");
  setTarget(character);
  setDesign(character?.voiceDesign ? normalizeVoiceDesign(character.voiceDesign) : { ...emptyVoiceDesign(), notes: character?.voiceKeywords ?? "" });
  setSource(character?.voiceKeywords ?? "");
  setSuggested(new Set());
  setSampleSuggested(false);
}
export function useVoiceDesignFormState() {
  const [voiceDesignValue, setVoiceDesignValue] = useState<VoiceDesign>(emptyVoiceDesign);
  const [voiceDesignSuggestedFields, setVoiceDesignSuggestedFields] = useState<Set<VoiceDesignSuggestedField>>(new Set());
  const [sampleTextSuggested, setSampleTextSuggested] = useState(false);
  const keywords = voiceDesignKeywords(voiceDesignValue);
  const setKeywords = (value: string) => setVoiceDesignValue({ ...emptyVoiceDesign(), notes: value });
  return { voiceDesignValue, setVoiceDesignValue, voiceDesignSuggestedFields, setVoiceDesignSuggestedFields, sampleTextSuggested, setSampleTextSuggested, keywords, setKeywords };
}
export async function generateBaseline(
  design: VoiceDesign,
  sampleText: string,
  count: number,
  settings: Omit<CandidateGenerationOptions, "kind" | "emotion" | "referenceCandidateId" | "voiceDesign"> & { speechRate: number },
  generate: CharactersViewModelProps["onGenerateCandidates"],
  report: (message: string, field?: string) => void,
  tags = false,
) {
  const inputError = baselineInputError(design, sampleText, tags);
  if (inputError) {
    report(inputError.message, inputError.field);
    return false;
  }
  return generate(voiceDesignKeywords(design), count, sampleText, { kind: "baseline", voiceDesign: design, ...settings });
}
