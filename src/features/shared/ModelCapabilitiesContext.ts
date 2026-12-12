import { createContext } from "react";
import type { StudioProject, TtsRegistry } from "../../types";

export type CfgScale = { key: string; default: number; scope: "line" | "voiceDesign" };

export type ModelCapabilities = {
  expressionControl: "emoji" | "tags";
  captionKind: "single" | "voice+style";
  cfgScales: CfgScale[];
  supportsRuntimeCfg: boolean;
  loaded: boolean;
};

export type RegistryCapabilities = TtsRegistry["selectedModelCapabilities"];

/** The v4.1 scales; also what the editor shows until the registry answers. */
export const V41_CFG_SCALES: readonly CfgScale[] = [
  { key: "textCfg", default: 3, scope: "line" },
  { key: "voiceCfg", default: 5, scope: "line" },
  { key: "captionCfg", default: 3, scope: "line" },
];

/** What the provider publishes; the selection feeds the fallback used until the registry answers. */
export type PublishedCapabilities = { capabilities: RegistryCapabilities | undefined; selection: StudioProject["ttsSelection"] };

export const ModelCapabilitiesContext = createContext<PublishedCapabilities | null>(null);
