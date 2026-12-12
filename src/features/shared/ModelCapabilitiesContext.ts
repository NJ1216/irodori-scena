import { createContext } from "react";
import type { StudioProject, TtsRegistry } from "../../types";

export type CfgScale = { key: string; default: number; scope: "line" | "voiceDesign" };
export type SpeechRateRange = { min: number; max: number };

export type ModelCapabilities = {
  expressionControl: "emoji" | "tags";
  captionKind: "single" | "voice+style";
  cfgScales: CfgScale[];
  supportsRuntimeCfg: boolean;
  /** Every 話速 control and AI rate range on the selected model stays inside this range (the stored range while unknown). */
  speechRateRange: SpeechRateRange;
  loaded: boolean;
};

export type RegistryCapabilities = TtsRegistry["selectedModelCapabilities"];

/** The v4.1 scales; also what the editor shows until the registry answers. */
export const V41_CFG_SCALES: readonly CfgScale[] = [
  { key: "textCfg", default: 3, scope: "line" },
  { key: "voiceCfg", default: 5, scope: "line" },
  { key: "captionCfg", default: 3, scope: "line" },
];

/** The v4.1 話速 range (the server's speech_rate_range.py). */
export const V41_SPEECH_RATE_RANGE: SpeechRateRange = { min: 0.7, max: 1.35 };

/** What any engine may store (the server's STORED_SPEECH_RATE_*). Used while the selected model's range is unknown
 * (no fresh capabilities yet, e.g. only a cached registry from an older build): the editor restricts nothing then,
 * and the server still clamps at generation. */
export const STORED_SPEECH_RATE_RANGE: SpeechRateRange = { min: 0.5, max: 2 };

/** The AI rate range a form starts with on every model (the server's DEFAULT_AI_SPEECH_RATE_*). */
export const DEFAULT_AI_SPEECH_RATE_RANGE: SpeechRateRange = V41_SPEECH_RATE_RANGE;

/** What the provider publishes; the selection feeds the fallback used until the registry answers. */
export type PublishedCapabilities = { capabilities: RegistryCapabilities | undefined; selection: StudioProject["ttsSelection"] };

export const ModelCapabilitiesContext = createContext<PublishedCapabilities | null>(null);
