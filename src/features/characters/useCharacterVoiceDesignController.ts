import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { Character, VoiceDesignEmotion } from "../../types";
import type { CharactersViewModelProps } from "./charactersViewModelTypes";
import { importBaselineReference, resetNewVoiceDesignIdentity } from "./characterViewModelHelpers";
import { useVoiceDesignFlow } from "./useVoiceDesignFlow";
import type { VoiceDesign } from "./voiceDesign";
import { applyVoiceDesignSuggestion, currentSelectsPayload, generateBaseline, initializeVoiceDesignForm, useVoiceDesignFormState, voiceSuggestionInputError } from "./voiceDesignFormState";
import type { VoiceDesignSuggestedField } from "./VoiceDesignForm";
import { isMeanFlowSelection } from "../shared/ttsSampling";
import type { CfgScale } from "../shared/ModelCapabilitiesContext";
import { useModelCapabilities } from "../shared/useModelCapabilities";
import { scaleDefault, voiceCaptionScaleDefault } from "./voiceDesignExpression";
import { useEmotionGuidance } from "./useEmotionGuidance";
import { useInlineValidation } from "../shared/useInlineValidation";
import { errorMessage } from "../../api-failure";
import { useAiRun } from "../shared/useAiRun";

type Params = Pick<CharactersViewModelProps, "project" | "connection" | "busy" | "onGenerateCandidates" | "onSaveVoiceDesign" | "onImportVoiceDesignReference" | "onClearCandidates" | "onNotice" | "onStatusNotice" | "onBusy">;

type Scales = ReturnType<typeof useVoiceDesignScales>;

/** Baseline request scales; v5 adds the style and tag guidance of step 2. A model without runtime CFG sends none. */
function baselineScales(supported: boolean, tags: boolean, scales: Scales) {
  if (!supported) return {};
  const { voiceDesignTextCfg: textCfg, voiceDesignVoiceCfg: voiceCfg, voiceDesignCaptionCfg: captionCfg } = scales;
  return { textCfg, voiceCfg, captionCfg, ...(tags ? { styleCfg: scales.voiceDesignStyleCfg, tagCfg: scales.voiceDesignTagCfg } : {}) };
}

/** The scales each request carries: step 2 for a baseline; for an emotion those plus the step-3 guidance (v5 adds style and tag). */
function requestSettings({ supported, tags, speechRate, scales, guidance }: { supported: boolean; tags: boolean; speechRate: number; scales: Scales; guidance: ReturnType<typeof useEmotionGuidance> }) {
  const emotionScales = supported ? { ...baselineScales(true, false, scales), emotionVoiceCfg: guidance.emotionVoiceCfg, ...(tags ? { styleCfg: guidance.emotionStyleCfg, tagCfg: guidance.emotionTagCfg } : {}) } : {};
  return { baseline: { speechRate, ...baselineScales(supported, tags, scales) }, emotion: { speechRate, ...emotionScales } };
}

/** Step 2 sliders; each unmoved one follows the selected model's default (the caption scale is 3 on v4.1). */
function useVoiceDesignScales(settings: { textCfg: number; voiceCfg: number }, expressionControl: "emoji" | "tags", cfgScales: CfgScale[]) {
  const [voiceDesignTextCfg, setVoiceDesignTextCfg] = useState(settings.textCfg);
  const [captionDraft, setVoiceDesignCaptionCfg] = useState<number | null>(null);
  const [styleDraft, setVoiceDesignStyleCfg] = useState<number | null>(null);
  const [tagDraft, setVoiceDesignTagCfg] = useState<number | null>(null);
  const voiceDesignCaptionCfg = captionDraft ?? (expressionControl === "tags" ? voiceCaptionScaleDefault(cfgScales) : 3);
  const voiceDesignStyleCfg = styleDraft ?? scaleDefault(cfgScales, "styleCfg", 5);
  const voiceDesignTagCfg = tagDraft ?? scaleDefault(cfgScales, "tagCfg", 5);
  // 基準ボイスへの追従 has no slider here (a baseline has no reference to follow); it is stored with the candidate.
  return { voiceDesignTextCfg, setVoiceDesignTextCfg, voiceDesignVoiceCfg: settings.voiceCfg, voiceDesignCaptionCfg, setVoiceDesignCaptionCfg, voiceDesignStyleCfg, setVoiceDesignStyleCfg, voiceDesignTagCfg, setVoiceDesignTagCfg };
}

async function importEmotionReference(file: File, emotion: VoiceDesignEmotion, voiceDesign: ReturnType<typeof useVoiceDesignFlow>, onImport: Params["onImportVoiceDesignReference"], report: (message: string) => void) {
  if (!voiceDesign.baselineCandidateId) return void report("先に基準ボイスを選んでください。");
  const candidate = await onImport(file, { kind: "emotion", emotion, referenceCandidateId: voiceDesign.baselineCandidateId });
  if (candidate) voiceDesign.setEmotionCandidateIds((current) => ({ ...current, [emotion]: candidate.id }));
}

/** The suggestion stops with its dialog (closed by any route, or unmounted with the page) and then applies nothing. */
function useVoiceSuggestionRun(open: boolean) {
  const run = useAiRun<"voice-design">();
  const { cancel } = run;
  useEffect(() => {
    if (!open) cancel();
  }, [open, cancel]);
  return run;
}

const characterContext = (target: Character | null) => (target ? JSON.stringify({ name: target.name, profile: target.profile, details: target.profileDetails ?? {}, voiceKeywords: target.voiceKeywords }) : "");

export function useCharacterVoiceDesignController(params: Params) {
  const form = useVoiceDesignFormState();
  const voiceDesignValidation = useInlineValidation();
  const voiceSuggestionValidation = useInlineValidation();
  const [sampleText, setSampleText] = useState("こんにちは。私はあなたの物語に寄り添うために、ここにいます。");
  const { expressionControl, cfgScales } = useModelCapabilities(params.project.ttsSelection);
  const voiceDesign = useVoiceDesignFlow({ ...params, onInvalid: voiceDesignValidation.report, expressionControl });
  const [count, setCount] = useState(3);
  const [baselineSpeechRate, setBaselineSpeechRate] = useState(1);
  const scales = useVoiceDesignScales(params.project.settings, expressionControl, cfgScales);
  const [name, setName] = useState("新規キャスト");
  const [profile, setProfile] = useState("");
  const [voiceSuggestionOpen, setVoiceSuggestionOpen] = useState(false);
  const [voiceDesignOpen, setVoiceDesignOpen] = useState(false);
  const [referenceVoiceTarget, setReferenceVoiceTarget] = useState<Character | null>(null);
  const [sourceKeywords, setSourceKeywords] = useState("");
  const sampleTextInput = useRef<HTMLTextAreaElement>(null);
  const suggestionRun = useVoiceSuggestionRun(voiceSuggestionOpen);
  const supportsRuntimeCfg = !isMeanFlowSelection(params.project.ttsSelection);
  const tags = expressionControl === "tags";
  const guidance = useEmotionGuidance({ baselineId: voiceDesign.baselineCandidateId, tags, baselineVoiceCfg: params.project.candidates.find((candidate) => candidate.id === voiceDesign.baselineCandidateId)?.voiceCfg, fallbackVoiceCfg: scales.voiceDesignVoiceCfg });
  const settings = requestSettings({ supported: supportsRuntimeCfg, tags, speechRate: baselineSpeechRate, scales, guidance });
  const generate = () => generateBaseline(form.voiceDesignValue, sampleText, count, settings.baseline, params.onGenerateCandidates, voiceDesignValidation.report, tags);
  const importVoiceDesignReference = (file: File) => importBaselineReference(file, params.onImportVoiceDesignReference, (id) => (voiceDesign.setBaselineCandidateId(id), voiceDesign.setEmotionCandidateIds({})));
  const importEmotionVoiceDesignReference = (file: File, emotion: VoiceDesignEmotion) => importEmotionReference(file, emotion, voiceDesign, params.onImportVoiceDesignReference, voiceDesignValidation.report);
  const setIncludeEmotions = (include: boolean) => {
    voiceDesign.setIncludeEmotions(include);
    if (!include) voiceDesign.setEmotionCandidateIds({});
  };
  const openVoiceDesign = () => {
    resetNewVoiceDesignIdentity(setReferenceVoiceTarget, setName);
    initializeVoiceDesignForm(null, setReferenceVoiceTarget, form.setVoiceDesignValue, setSourceKeywords, form.setVoiceDesignSuggestedFields, form.setSampleTextSuggested);
    voiceDesign.resetVoiceDesignSession();
    voiceDesignValidation.clear();
    setVoiceDesignOpen(true);
  };
  const closeVoiceDesign = () => (setVoiceDesignOpen(false), setReferenceVoiceTarget(null), voiceDesignValidation.clear());
  const clearVoiceDesignCandidates = async () => (await params.onClearCandidates(), voiceDesign.resetVoiceDesignSession());
  async function suggestVoiceDesign(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const inputError = voiceSuggestionInputError(sourceKeywords, params.connection.model);
    if (inputError) return void voiceSuggestionValidation.report(inputError.message, inputError.field);
    voiceSuggestionValidation.clear();
    params.onBusy("voice-design-suggestion");
    try {
      const payload = { keywords: sourceKeywords, character_context: characterContext(referenceVoiceTarget), current_selects: currentSelectsPayload(form.voiceDesignValue) };
      const outcome = await suggestionRun.run("voice-design", (signal) => api.suggestVoiceDesign(payload, signal));
      if (outcome.cancelled) return;
      applyVoiceDesignSuggestion(outcome.value, form, setSampleText, voiceDesign);
      setVoiceSuggestionOpen(false);
      params.onStatusNotice("AIの声設計と試聴台詞を反映しました。必要なら編集して候補を生成してください。");
    } catch (error) {
      params.onNotice(`AIに声の設計を相談できませんでした: ${errorMessage(error)}`);
    } finally {
      params.onBusy(null);
    }
  }
  const beginReferenceVoiceDesign = (character: Character) => {
    initializeVoiceDesignForm(character, setReferenceVoiceTarget, form.setVoiceDesignValue, setSourceKeywords, form.setVoiceDesignSuggestedFields, form.setSampleTextSuggested, setSampleText);
    voiceDesign.resetVoiceDesignSession();
    voiceDesignValidation.clear();
    setVoiceDesignOpen(true);
  };
  const setVoiceDesignValue = (value: VoiceDesign, field?: VoiceDesignSuggestedField) => {
    form.setVoiceDesignValue(value);
    voiceDesignValidation.clearForm();
    if (field === "notes" || field === "styleNotes") voiceDesignValidation.clear(field);
    if (field)
      form.setVoiceDesignSuggestedFields((current) => {
        const next = new Set(current);
        next.delete(field);
        return next;
      });
  };
  return {
    ...form,
    setVoiceDesignValue,
    sampleText,
    setSampleText: (value: string) => (setSampleText(value), voiceDesignValidation.clear("sampleText")),
    ...voiceDesign,
    voiceDesignValidation,
    voiceSuggestionValidation,
    setVoiceSuggestionOpen: (open: boolean) => (setVoiceSuggestionOpen(open), voiceSuggestionValidation.clear()),
    setSourceKeywords: (value: string) => (setSourceKeywords(value), voiceSuggestionValidation.clear("sourceKeywords")),
    setIncludeEmotions,
    openVoiceDesign,
    closeVoiceDesign,
    clearVoiceDesignCandidates,
    count,
    setCount,
    baselineSpeechRate,
    setBaselineSpeechRate,
    ...scales,
    ...guidance,
    emotionGenerationSettings: settings.emotion,
    supportsRuntimeCfg,
    expressionControl,
    name,
    setName,
    profile,
    setProfile,
    voiceSuggestionOpen,
    voiceDesignOpen,
    referenceVoiceTarget,
    setReferenceVoiceTarget,
    sourceKeywords,
    sampleTextInput,
    suggestingVoice: params.busy === "voice-design-suggestion",
    insertSampleText: (next: string) => (setSampleText(next), form.setSampleTextSuggested(false)),
    generate,
    importVoiceDesignReference,
    importEmotionVoiceDesignReference,
    suggestVoiceDesign,
    beginReferenceVoiceDesign,
  };
}
