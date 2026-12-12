import { act, render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import type { ReactNode } from "react";
import { vi } from "vitest";
import { ModelCapabilitiesContext } from "../shared/ModelCapabilitiesContext";
import { V41_EMOTION_TEXTS, V5_EMOTION_TEXTS } from "./voiceDesignExpression";
import { useCharacterVoiceDesignController } from "./useCharacterVoiceDesignController";
import { useVoiceDesignFlow } from "./useVoiceDesignFlow";
import { VoiceDesignGenerationControls } from "./VoiceDesignGenerationControls";
import type { CharactersViewModel } from "./useCharactersViewModel";
import { VoiceDesignForm, type VoiceDesignSuggestedField } from "./VoiceDesignForm";
import { emptyVoiceDesign, type VoiceDesign } from "./voiceDesign";

function Harness() {
  const [value, setValue] = useState<VoiceDesign>(emptyVoiceDesign);
  const [suggested, setSuggested] = useState<Set<VoiceDesignSuggestedField>>(new Set(["age", "qualities"]));
  return (
    <VoiceDesignForm
      value={value}
      suggested={suggested}
      onChange={(next, field) => {
        setValue(next);
        setSuggested((current) => {
          const copy = new Set(current);
          copy.delete(field);
          return copy;
        });
      }}
    />
  );
}

describe("VoiceDesignForm", () => {
  it("supports clearing single selection and unrestricted multi-selection without closing", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const age = screen.getByRole("button", { name: "年齢" });
    await user.click(age);
    await user.click(screen.getByRole("option", { name: "小学校低学年" }));
    expect(age).toHaveTextContent("小学校低学年");
    expect(age.closest("label")).not.toHaveClass("is-ai-suggested");
    await user.click(screen.getByRole("button", { name: "声質" }));
    await user.click(screen.getByRole("checkbox", { name: "太い" }));
    await user.click(screen.getByRole("checkbox", { name: "細い" }));
    expect(screen.getByRole("checkbox", { name: "太い" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "細い" })).toBeChecked();
  });

  it("opens from the keyboard and closes with Escape", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const gender = screen.getByRole("button", { name: "性別" });
    gender.focus();
    await user.keyboard("{ArrowDown}");
    expect(gender).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(gender).toHaveAttribute("aria-expanded", "false");
  });
});

const v5Capabilities = {
  expressionControl: "tags" as const,
  captionKind: "voice+style" as const,
  cfgScales: [
    { key: "textCfg", default: 3, scope: "line" as const },
    { key: "voiceCfg", default: 5, scope: "line" as const },
    { key: "voiceCaptionCfg", default: 4, scope: "voiceDesign" as const },
  ],
};
const v41Capabilities = { expressionControl: "emoji" as const, captionKind: "single" as const, cfgScales: [] };
const withCapabilities = (capabilities: typeof v5Capabilities | typeof v41Capabilities) =>
  function Wrapper({ children }: { children: ReactNode }) {
    return <ModelCapabilitiesContext.Provider value={{ capabilities, selection: undefined }}>{children}</ModelCapabilitiesContext.Provider>;
  };

describe("Voice Design on v4.1 and v5", () => {
  it("labels the follow-the-voice-description slider by generation", () => {
    const model = {
      baselineSpeechRate: 1,
      setBaselineSpeechRate: vi.fn(),
      supportsRuntimeCfg: true,
      voiceDesignTextCfg: 3,
      setVoiceDesignTextCfg: vi.fn(),
      voiceDesignVoiceCfg: 5,
      setVoiceDesignVoiceCfg: vi.fn(),
      voiceDesignCaptionCfg: 3,
      setVoiceDesignCaptionCfg: vi.fn(),
      voiceDesignStyleCfg: 5,
      setVoiceDesignStyleCfg: vi.fn(),
      voiceDesignTagCfg: 5,
      setVoiceDesignTagCfg: vi.fn(),
      expressionControl: "emoji",
    } as unknown as CharactersViewModel;
    const { rerender } = render(<VoiceDesignGenerationControls model={model} />);
    expect(screen.getByText("captionCfg")).toBeTruthy();
    expect(screen.queryByText("voiceCaptionCfg")).toBeNull();
    rerender(<VoiceDesignGenerationControls model={{ ...model, expressionControl: "tags" } as CharactersViewModel} />);
    expect(screen.getByText("voiceCaptionCfg")).toBeTruthy();
    expect(screen.queryByText("captionCfg")).toBeNull();
  });

  it("seeds the emotion lines per generation and swaps only unedited lines on a model switch", () => {
    const params = { onGenerateCandidates: vi.fn(), onSaveVoiceDesign: vi.fn(), onInvalid: vi.fn() };
    const { result, rerender } = renderHook(({ control }: { control: "emoji" | "tags" }) => useVoiceDesignFlow({ ...params, expressionControl: control }), { initialProps: { control: "emoji" as "emoji" | "tags" } });
    expect(result.current.emotionTexts).toEqual(V41_EMOTION_TEXTS);
    act(() => result.current.setEmotionTexts({ ...result.current.emotionTexts, joy: "自分の台詞" }));
    rerender({ control: "tags" });
    expect(result.current.emotionTexts).toEqual({ ...V5_EMOTION_TEXTS, joy: "自分の台詞" });
    rerender({ control: "emoji" });
    expect(result.current.emotionTexts).toEqual({ ...V41_EMOTION_TEXTS, joy: "自分の台詞" });
  });

  it("starts the v5 slider at the model's voice caption scale and sends it as captionCfg", async () => {
    const onGenerateCandidates = vi.fn().mockResolvedValue(true);
    const project = { ttsSelection: undefined, settings: { textCfg: 3, voiceCfg: 5 }, candidates: [] };
    const params = { project, connection: {}, busy: null, onGenerateCandidates, onSaveVoiceDesign: vi.fn(), onImportVoiceDesignReference: vi.fn(), onClearCandidates: vi.fn(), onNotice: vi.fn(), onStatusNotice: vi.fn(), onBusy: vi.fn() } as unknown as Parameters<typeof useCharacterVoiceDesignController>[0];
    const v5 = renderHook(() => useCharacterVoiceDesignController(params), { wrapper: withCapabilities(v5Capabilities) });
    expect(v5.result.current.expressionControl).toBe("tags");
    expect(v5.result.current.voiceDesignCaptionCfg).toBe(4);
    act(() => v5.result.current.setVoiceDesignValue({ qualities: [], notes: "落ち着いた声" }));
    act(() => v5.result.current.setVoiceDesignCaptionCfg(6.5));
    await act(async () => void (await v5.result.current.generate()));
    expect(onGenerateCandidates.mock.calls[0][3]).toMatchObject({ kind: "baseline", captionCfg: 6.5, textCfg: 3, voiceCfg: 5 });

    const v41 = renderHook(() => useCharacterVoiceDesignController(params), { wrapper: withCapabilities(v41Capabilities) });
    expect(v41.result.current.expressionControl).toBe("emoji");
    expect(v41.result.current.voiceDesignCaptionCfg).toBe(3);
    act(() => v41.result.current.setVoiceDesignValue({ qualities: [], notes: "落ち着いた声" }));
    await act(async () => void (await v41.result.current.generate()));
    expect(Object.keys(onGenerateCandidates.mock.calls[1][3]).sort()).toEqual(["captionCfg", "kind", "speechRate", "textCfg", "voiceCfg", "voiceDesign"]);
    expect(onGenerateCandidates.mock.calls[1][3].captionCfg).toBe(3);
  });
});
