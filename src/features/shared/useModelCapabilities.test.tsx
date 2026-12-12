import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { TtsProjectSelection, TtsRegistry } from "../../types";
import { ModelCapabilitiesProvider } from "./ModelCapabilitiesProvider";
import { modelRegistryCache } from "./modelRegistryCache";
import { MEANFLOW_MODEL_REPO, MEANFLOW_MODEL_REVISION } from "./ttsSampling";
import { captionSupportedFor, useModelCapabilities } from "./useModelCapabilities";

const selectionFor = (repo: string, revision: string): TtsProjectSelection => ({
  engine: { repo: "engine", commit: "commit", externalId: null },
  model: { repo, revision },
  codecRevision: "codec",
  optimizationProfile: "compatible",
});
const v41 = selectionFor("model-v41", "r1");
const v5 = selectionFor("model-v5", "r5");
const meanflow = selectionFor(MEANFLOW_MODEL_REPO, MEANFLOW_MODEL_REVISION);

const line = (key: string, value: number) => ({ key, default: value, scope: "line" as const });
const v41Scales = [line("textCfg", 3), line("voiceCfg", 5), line("captionCfg", 3)];
const v5Scales = [line("textCfg", 3), line("voiceCfg", 5), line("styleCfg", 5), line("tagCfg", 5), { key: "voiceCaptionCfg", default: 3, scope: "voiceDesign" as const }];

const registry = (projectSelection: TtsProjectSelection | null, capabilities: TtsRegistry["selectedModelCapabilities"]): TtsRegistry => ({ version: 1, defaultEngineId: null, defaultModelId: null, engines: [], models: [], libraries: [], projectSelection, selectedModelCapabilities: capabilities }) as TtsRegistry;

function wrapperFor(selection: TtsProjectSelection | undefined) {
  return ({ children }: { children: ReactNode }) => <ModelCapabilitiesProvider selection={selection}>{children}</ModelCapabilitiesProvider>;
}

describe("useModelCapabilities", () => {
  beforeEach(() => {
    modelRegistryCache.reset();
    vi.restoreAllMocks();
  });

  it("returns the v4.1 defaults without a provider or while loading", () => {
    vi.spyOn(api, "ttsRegistry").mockReturnValue(new Promise(() => {}));
    const bare = renderHook(() => useModelCapabilities());
    expect(bare.result.current).toMatchObject({ expressionControl: "emoji", captionKind: "single", supportsRuntimeCfg: true, loaded: false });
    expect(bare.result.current.cfgScales.map((scale) => scale.key)).toEqual(["textCfg", "voiceCfg", "captionCfg"]);
    const loading = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(meanflow) });
    expect(loading.result.current).toMatchObject({ expressionControl: "emoji", loaded: false, supportsRuntimeCfg: false });
  });

  it("reads emoji and three scales for a v4.1 registry", () => {
    modelRegistryCache.setTts(registry(null, { expressionControl: "emoji", captionKind: "single", cfgScales: v41Scales, supportsRuntimeCfg: true }));
    const { result } = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(v41) });
    expect(result.current).toMatchObject({ expressionControl: "emoji", captionKind: "single", supportsRuntimeCfg: true, loaded: true });
    expect(result.current.cfgScales).toEqual(v41Scales);
  });

  it("reads tags, voice+style and five scales for a v5 registry", () => {
    modelRegistryCache.setTts(registry(null, { expressionControl: "tags", captionKind: "voice+style", cfgScales: v5Scales }));
    const { result } = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(v5) });
    expect(result.current).toMatchObject({ expressionControl: "tags", captionKind: "voice+style", supportsRuntimeCfg: true, loaded: true });
    expect(result.current.cfgScales).toHaveLength(5);
  });

  it("reports no runtime CFG for a MeanFlow registry with an empty scale list", () => {
    modelRegistryCache.setTts(registry(null, { expressionControl: "emoji", captionKind: "single", cfgScales: [] }));
    const { result } = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(meanflow) });
    expect(result.current.supportsRuntimeCfg).toBe(false);
    expect(result.current.cfgScales).toEqual([]);
    expect(result.current.loaded).toBe(true);
  });

  it("falls back to v4.1 defaults when the registry lacks the new keys", () => {
    modelRegistryCache.setTts(registry(null, { voiceDesign: true }));
    const { result } = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(v41) });
    expect(result.current).toMatchObject({ expressionControl: "emoji", captionKind: "single", supportsRuntimeCfg: true });
    expect(result.current.cfgScales.map((scale) => scale.key)).toEqual(["textCfg", "voiceCfg", "captionCfg"]);
  });

  it("falls back to the defaults when the capabilities are null", () => {
    modelRegistryCache.setTts(registry(null, null));
    const { result } = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(v41) });
    expect(result.current).toMatchObject({ expressionControl: "emoji", captionKind: "single", supportsRuntimeCfg: true });
  });

  it("yields the v4.1 defaults without throwing or an unhandled rejection when the registry request fails", async () => {
    const unhandled = vi.fn();
    process.on("unhandledRejection", unhandled);
    const request = vi.spyOn(api, "ttsRegistry").mockRejectedValue(new Error("offline"));
    const { result } = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(v41) });
    await waitFor(() => expect(request).toHaveBeenCalledOnce());
    await new Promise((resolve) => setTimeout(resolve, 20));
    process.off("unhandledRejection", unhandled);
    expect(unhandled).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ expressionControl: "emoji", captionKind: "single", supportsRuntimeCfg: true, loaded: false });
    expect(result.current.cfgScales.map((scale) => scale.key)).toEqual(["textCfg", "voiceCfg", "captionCfg"]);
  });

  it("allows captions for voice+style models whatever the repo suffix, and keeps the v2/v3 rule otherwise", () => {
    expect(captionSupportedFor("Aratako/Irodori-TTS-500M-v3", "voice+style")).toBe(true);
    expect(captionSupportedFor("x-v2", "voice+style")).toBe(true);
    expect(captionSupportedFor("Aratako/Irodori-TTS-500M-v3", "single")).toBe(false);
    expect(captionSupportedFor("x-v2", "single")).toBe(false);
    expect(captionSupportedFor("Aratako/Irodori-TTS-v4", "single")).toBe(true);
    expect(captionSupportedFor(undefined, "single")).toBe(true);
  });

  it("follows the cached registry when the active model switches, without a remount", () => {
    modelRegistryCache.setTts(registry(null, { expressionControl: "emoji", captionKind: "single", cfgScales: v41Scales }));
    const request = vi.spyOn(api, "ttsRegistry");
    const { result } = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(v41) });
    expect(result.current.expressionControl).toBe("emoji");
    act(() => modelRegistryCache.setTts({ ...registry(null, { expressionControl: "tags", captionKind: "voice+style", cfgScales: v5Scales }), activeModelId: "model-v5" }));
    expect(result.current).toMatchObject({ expressionControl: "tags", captionKind: "voice+style", loaded: true });
    expect(result.current.cfgScales).toHaveLength(5);
    expect(request).not.toHaveBeenCalled();
  });

  it("loads the registry once when nothing is cached and then follows later cache updates", async () => {
    vi.spyOn(api, "ttsRegistry").mockResolvedValue(registry(null, { expressionControl: "tags", captionKind: "voice+style", cfgScales: v5Scales }));
    const { result } = renderHook(() => useModelCapabilities(), { wrapper: wrapperFor(v5) });
    await waitFor(() => expect(result.current.expressionControl).toBe("tags"));
    act(() => modelRegistryCache.setTts(registry(null, { expressionControl: "emoji", captionKind: "single", cfgScales: v41Scales })));
    expect(result.current.expressionControl).toBe("emoji");
  });
});
