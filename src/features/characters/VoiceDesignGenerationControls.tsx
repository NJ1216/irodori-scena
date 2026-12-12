import { EditableRangeControl } from "../shared/EditableRangeControl";
import { lineCfgMeaning } from "../script/cfgScaleLabels";
import type { CharactersViewModel } from "./useCharactersViewModel";
import { useModelCapabilities } from "../shared/useModelCapabilities";

/** Step 2 (baseline, no reference to follow): 基準ボイスへの追従 is not offered. v5 adds the style and tag guidance. */
export function VoiceDesignGenerationControls({ model }: { model: CharactersViewModel }) {
  const tags = model.expressionControl === "tags";
  const { speechRateRange } = useModelCapabilities();
  return (
    <section className="voice-design-generation-controls" aria-label="VoiceDesign生成設定">
      <EditableRangeControl label="基準話速" value={model.baselineSpeechRate} minimum={speechRateRange.min} maximum={speechRateRange.max} step={0.01} unit="倍" onChange={model.setBaselineSpeechRate} />
      {model.supportsRuntimeCfg && (
        <>
          <EditableRangeControl label={lineCfgMeaning.textCfg} technicalLabel="textCfg" value={model.voiceDesignTextCfg} minimum={0} maximum={10} step={0.1} onChange={model.setVoiceDesignTextCfg} />
          <EditableRangeControl label="声の指定への追従" technicalLabel={tags ? "voiceCaptionCfg" : "captionCfg"} value={model.voiceDesignCaptionCfg} minimum={0} maximum={10} step={0.1} onChange={model.setVoiceDesignCaptionCfg} />
          {tags && (
            <>
              <EditableRangeControl label={lineCfgMeaning.styleCfg} technicalLabel="styleCfg" value={model.voiceDesignStyleCfg} minimum={0} maximum={10} step={0.1} onChange={model.setVoiceDesignStyleCfg} />
              <EditableRangeControl label={lineCfgMeaning.tagCfg} technicalLabel="tagCfg" value={model.voiceDesignTagCfg} minimum={0} maximum={10} step={0.1} onChange={model.setVoiceDesignTagCfg} />
            </>
          )}
        </>
      )}
    </section>
  );
}

/** Step 3 (baseline as reference): follow the baseline voice; v5 adds the style and tag guidance. */
export function VoiceDesignEmotionControls({ model }: { model: CharactersViewModel }) {
  if (!model.supportsRuntimeCfg) return null;
  // Keyed so a slider's reset target (its value at mount) is the current baseline's, not the first one's.
  return <EmotionSliders key={`${model.baselineCandidateId ?? ""}|${model.expressionControl}`} model={model} />;
}

function EmotionSliders({ model }: { model: CharactersViewModel }) {
  const tags = model.expressionControl === "tags";
  return (
    <section className="voice-design-generation-controls" aria-label="感情候補の生成設定">
      <EditableRangeControl label={lineCfgMeaning.voiceCfg} technicalLabel="voiceCfg" value={model.emotionVoiceCfg} minimum={0} maximum={10} step={0.1} onChange={model.setEmotionVoiceCfg} />
      {tags && (
        <>
          <EditableRangeControl label={lineCfgMeaning.styleCfg} technicalLabel="styleCfg" value={model.emotionStyleCfg} minimum={0} maximum={10} step={0.1} onChange={model.setEmotionStyleCfg} />
          <EditableRangeControl label={lineCfgMeaning.tagCfg} technicalLabel="tagCfg" value={model.emotionTagCfg} minimum={0} maximum={10} step={0.1} onChange={model.setEmotionTagCfg} />
        </>
      )}
    </section>
  );
}
