import { useContext } from "react";
import type { TtsProjectSelection } from "../../types";
import { ModelCapabilitiesContext, STORED_SPEECH_RATE_RANGE, V41_CFG_SCALES, type ModelCapabilities, type RegistryCapabilities, type SpeechRateRange } from "./ModelCapabilitiesContext";
import { modelRegistryCache } from "./modelRegistryCache";
import { isMeanFlowSelection } from "./ttsSampling";

/** Maps the registry's selected-model capabilities onto what the editor needs; missing fields mean v4.1. */
function deriveModelCapabilities(capabilities: RegistryCapabilities | undefined, selection: TtsProjectSelection | null | undefined): ModelCapabilities {
  const heuristicCfg = !isMeanFlowSelection(selection);
  const scales = capabilities?.cfgScales;
  return {
    expressionControl: capabilities?.expressionControl === "tags" ? "tags" : "emoji",
    captionKind: capabilities?.captionKind === "voice+style" ? "voice+style" : "single",
    cfgScales: scales ? [...scales] : [...V41_CFG_SCALES],
    supportsRuntimeCfg: scales ? scales.length > 0 : heuristicCfg,
    speechRateRange: capabilities?.speechRateRange ?? STORED_SPEECH_RATE_RANGE, // unknown engine: restrict nothing
    loaded: capabilities !== undefined && capabilities !== null,
  };
}

/** Caption support: voice+style models always; older models by the v2/v3 repo-name rule. */
export function captionSupportedFor(modelRepo: string | undefined, captionKind: ModelCapabilities["captionKind"]): boolean {
  return captionKind === "voice+style" || (!modelRepo?.endsWith("-v3") && !modelRepo?.endsWith("-v2"));
}

/** The selected model's 話速 range for edits made outside React (batch steps). Like the provider, it trusts only a
 * registry fetched in this session; a stale or rangeless cache means the engine is unknown and nothing is restricted. */
export function activeSpeechRateRange(): SpeechRateRange {
  const range = modelRegistryCache.ttsIsFresh() ? modelRegistryCache.tts()?.selectedModelCapabilities?.speechRateRange : undefined;
  return range ?? STORED_SPEECH_RATE_RANGE;
}

/** Selected-model capabilities for the editor. `selection` only feeds the v4.1-era fallback while nothing is loaded. */
export function useModelCapabilities(selection?: TtsProjectSelection | null): ModelCapabilities {
  const published = useContext(ModelCapabilitiesContext);
  return deriveModelCapabilities(published?.capabilities, selection ?? published?.selection);
}
