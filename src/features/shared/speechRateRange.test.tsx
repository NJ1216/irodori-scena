import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../../tests/fixtures/project-contract.json";
import { api } from "../../api";
import type { DraftJob, LlmConnection, StudioProject, TtsProjectSelection, TtsRegistry } from "../../types";
import { AiDirectionDialog } from "../direction/AiDirectionDialog";
import { PerformanceSettingsFields } from "../draft/DraftPerformanceSettings";
import { ScriptSpeakerRail } from "../script/ScriptSpeakerRail";
import type { ProjectEditSession } from "../studio/projectEditSession";
import type { DraftPerformanceSettings } from "../studio/types";
import { useDraftComposerState } from "../studio/useDraftComposerState";
import { ModelCapabilitiesProvider } from "./ModelCapabilitiesProvider";
import { modelRegistryCache } from "./modelRegistryCache";
import { activeSpeechRateRange, useModelCapabilities } from "./useModelCapabilities";

// 話速 follows the selected model's range: v4.1 0.7-1.35, v5 0.5-2.0 (v5 support design, section 9).
const selection: TtsProjectSelection = { engine: { repo: "e", commit: "c", externalId: null }, model: { repo: "m", revision: "r" }, codecRevision: "c", optimizationProfile: "compatible" };
const V41 = { min: 0.7, max: 1.35 };
const V5 = { min: 0.5, max: 2 };
const UNKNOWN = { min: 0.5, max: 2 }; // the stored range: nothing is restricted until the engine is known
const project = structuredClone(fixture) as unknown as StudioProject;

function useEngine(range: { min: number; max: number } | null, expressionControl: "emoji" | "tags" = "emoji") {
  const selectedModelCapabilities = range ? { expressionControl, speechRateRange: range } : { expressionControl };
  modelRegistryCache.setTts({ version: 1, defaultEngineId: null, defaultModelId: null, engines: [], models: [], libraries: [], projectSelection: selection, selectedModelCapabilities } as TtsRegistry);
}

const withProvider = (children: React.ReactNode) => <ModelCapabilitiesProvider selection={selection}>{children}</ModelCapabilitiesProvider>;

describe("speech rate range per engine", () => {
  beforeEach(() => modelRegistryCache.reset());
  afterEach(() => vi.restoreAllMocks());

  it("reads the range from fresh capabilities and restricts nothing while the engine is unknown", () => {
    const hookRange = () => renderHook(() => useModelCapabilities(), { wrapper: ({ children }) => withProvider(children) }).result.current.speechRateRange;
    expect(hookRange()).toEqual(UNKNOWN); // nothing loaded yet
    expect(activeSpeechRateRange()).toEqual(UNKNOWN);
    useEngine(V41);
    expect(hookRange()).toEqual(V41);
    expect(activeSpeechRateRange()).toEqual(V41);
    useEngine(V5, "tags");
    expect(hookRange()).toEqual(V5);
    expect(activeSpeechRateRange()).toEqual(V5);
    useEngine(null); // a registry from an older build has no range
    expect(hookRange()).toEqual(UNKNOWN);
    expect(activeSpeechRateRange()).toEqual(UNKNOWN);
  });

  it("does not trust a range restored from the local cache before fresh capabilities arrive", () => {
    useEngine(V41);
    vi.spyOn(modelRegistryCache, "ttsIsFresh").mockReturnValue(false);
    expect(activeSpeechRateRange()).toEqual(UNKNOWN);
  });

  it("limits the common 話速 slider and clamps a typed value at commit on v4.1, keeping the stored value displayed", () => {
    useEngine(V41);
    const onSettings = vi.fn();
    const stored = { ...project, settings: { ...project.settings, speechRate: 1.8 } };
    render(withProvider(<ScriptSpeakerRail project={stored} onPlayReference={vi.fn()} playingReferenceCharacterId={null} onSettings={onSettings} onEditScriptContext={vi.fn()} onOpenCastSwitch={vi.fn()} />));
    const slider = screen.getByLabelText("共通の話速（スライダー）");
    expect(slider).toHaveAttribute("min", "0.7");
    expect(slider).toHaveAttribute("max", "1.35");
    const label = screen.getByLabelText("共通の話速");
    expect(label).toHaveTextContent("1.80 倍");
    expect(onSettings).not.toHaveBeenCalled(); // nothing is rewritten on load
    fireEvent.click(label);
    label.textContent = "2";
    fireEvent.blur(label);
    expect(onSettings).toHaveBeenCalledWith({ speechRate: 1.35 });
  });

  it("starts the AI rate range at 0.7-1.35 and limits the draft composer inputs to the engine range", () => {
    const initial = renderHook(() => useDraftComposerState()).result.current[0].performance;
    expect([initial.speechRateMin, initial.speechRateMax]).toEqual([0.7, 1.35]);
    useEngine(V5, "tags");
    const performance: DraftPerformanceSettings = { ...initial };
    render(withProvider(<PerformanceSettingsFields performance={performance} simultaneousCues={false} simultaneousCuesDisabled overlappingSpeech={false} onPerformanceChange={vi.fn()} onSimultaneousCues={vi.fn()} onOverlappingSpeech={vi.fn()} />));
    expect(screen.getByLabelText("話速の最小値")).toHaveAttribute("min", "0.5");
    expect(screen.getByLabelText("話速の最大値")).toHaveAttribute("max", "2");
  });

  it("keeps an out-of-range draft in the composer and reports it at commit without saving", async () => {
    useEngine(V41);
    const onChange = vi.fn();
    render(
      withProvider(<PerformanceSettingsFields performance={{ speechRateMin: 0.7, speechRateMax: 1.35, gapMin: 0, gapMax: 5, allowedEmojis: [] }} simultaneousCues={false} simultaneousCuesDisabled overlappingSpeech={false} onPerformanceChange={onChange} onSimultaneousCues={vi.fn()} onOverlappingSpeech={vi.fn()} />),
    );
    const max = screen.getByLabelText("話速の最大値");
    await userEvent.setup().clear(max);
    await userEvent.setup().type(max, "1.6{Enter}");
    expect(max).toHaveValue(1.6);
    expect(max).toHaveAttribute("aria-invalid", "true");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("reports an AI direction rate range outside the v4.1 range and sends nothing", async () => {
    useEngine(V41);
    const user = userEvent.setup();
    const start = vi.spyOn(api, "startAiJob").mockResolvedValue({} as DraftJob);
    const session = { runServer: (action: (token: unknown) => Promise<unknown>) => action({}) } as unknown as ProjectEditSession;
    render(withProvider(<AiDirectionDialog project={project} projectSession={session} connection={{ model: "m" } as LlmConnection} onClose={vi.fn()} onComplete={vi.fn()} onNotice={vi.fn()} />));
    const min = screen.getByLabelText("話速の最小値");
    expect(min).toHaveValue(0.7);
    await user.clear(min);
    await user.type(min, "0.5");
    await user.click(screen.getByRole("button", { name: "AI演出を反映" }));
    expect(await screen.findByText("話速は0.7〜1.35の範囲で入力してください。")).toBeInTheDocument();
    expect(min).toHaveValue(0.5); // the draft is kept
    expect(start).not.toHaveBeenCalled();
    await user.clear(min);
    await user.type(min, "0.8");
    await user.click(screen.getByRole("button", { name: "AI演出を反映" }));
    await waitFor(() => expect(start).toHaveBeenCalled());
    expect(start.mock.calls[0][0]).toMatchObject({ speech_rate_min: 0.8, speech_rate_max: 1.35 });
    await act(async () => undefined);
  });
});
