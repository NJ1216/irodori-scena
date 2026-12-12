import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { ModelCapabilitiesContext } from "../shared/ModelCapabilitiesContext";
import { useCharacterVoiceDesignController } from "./useCharacterVoiceDesignController";
import { useEmotionGuidance } from "./useEmotionGuidance";
import { VoiceDesignEmotionControls, VoiceDesignGenerationControls } from "./VoiceDesignGenerationControls";
import type { CharactersViewModel } from "./useCharactersViewModel";
import { VoiceDesignForm } from "./VoiceDesignForm";
import { emptyVoiceDesign, hasVoiceDesignInput, normalizeVoiceDesign, voiceDesignKeywords, type VoiceDesign } from "./voiceDesign";
import { baselineInputError, currentSelectsPayload, generateBaseline, mergeVoiceDesignSuggestion } from "./voiceDesignFormState";

const design = (changes: Partial<VoiceDesign> = {}): VoiceDesign => ({ ...emptyVoiceDesign(), age: "20代", ...changes });
const formProps = { suggested: new Set<never>(), onChange: vi.fn() };

describe("Voice Design form groups", () => {
  it("shows two groups on v5 with the approved headings, labels and placeholders", () => {
    render(<VoiceDesignForm {...formProps} value={design()} expressionControl="tags" />);
    expect(screen.getByRole("heading", { name: "声の特徴（だれの声か）" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "話しぶり（どう話すか）" })).toBeTruthy();
    expect(screen.getByLabelText("声の特徴の追加要望")).toHaveAttribute("placeholder", "例: 少しかすれた声、鼻にかかった甘い声、よく通る澄んだ声");
    expect(screen.getByLabelText(/話しぶりの追加要望/)).toHaveAttribute("placeholder", "例: ゆっくり落ち着いて、語尾をやわらかく、はきはきと明るく");
    expect(screen.queryByText("追加要望・備考")).toBeNull();
    const order = screen.getAllByRole("heading").map((heading) => heading.textContent);
    expect(order).toEqual(["声の特徴（だれの声か）", "話しぶり（どう話すか）"]);
    expect(screen.getByRole("button", { name: "話し方" })).toBeTruthy();
  });

  it("keeps the v4.1 form as it was and shows the delivery field only when it holds text", () => {
    const { rerender } = render(<VoiceDesignForm {...formProps} value={design()} expressionControl="emoji" />);
    expect(screen.getByLabelText("追加要望・備考")).toHaveAttribute("placeholder", "選択肢にない特徴や補足");
    expect(screen.queryByLabelText("話しぶりの追加要望")).toBeNull();
    expect(screen.queryAllByRole("heading")).toHaveLength(0);
    rerender(<VoiceDesignForm {...formProps} value={design({ styleNotes: "ゆっくり" })} expressionControl="emoji" />);
    expect(screen.getByLabelText(/話しぶりの追加要望/)).toHaveValue("ゆっくり");
  });

  it("passes typed text through untouched and names the field", () => {
    const onChange = vi.fn();
    render(<VoiceDesignForm suggested={new Set()} onChange={onChange} value={design()} expressionControl="tags" styleNotesError="x" />);
    const long = "あ".repeat(700);
    fireEvent.change(screen.getByLabelText(/話しぶりの追加要望/), { target: { value: long } });
    expect(onChange).toHaveBeenCalledWith({ ...design(), styleNotes: long }, "styleNotes");
    expect(screen.getByLabelText(/話しぶりの追加要望/)).toHaveAttribute("aria-invalid", "true");
  });
});

describe("Voice Design delivery field stays once shown (v4.1)", () => {
  it("keeps showing 話しぶりの追加要望 after the text is cleared, without remounting", () => {
    const onChange = vi.fn();
    const { rerender } = render(<VoiceDesignForm suggested={new Set()} onChange={onChange} value={design({ styleNotes: "ゆっくり" })} expressionControl="emoji" />);
    const field = screen.getByLabelText(/話しぶりの追加要望/);
    rerender(<VoiceDesignForm suggested={new Set()} onChange={onChange} value={design({ styleNotes: "" })} expressionControl="emoji" />);
    expect(screen.getByLabelText(/話しぶりの追加要望/)).toBe(field);
  });

  it("shows it once text arrives later and then keeps it", () => {
    const props = { suggested: new Set<never>(), onChange: vi.fn(), expressionControl: "emoji" as const };
    const { rerender } = render(<VoiceDesignForm {...props} value={design()} />);
    expect(screen.queryByLabelText(/話しぶりの追加要望/)).toBeNull();
    rerender(<VoiceDesignForm {...props} value={design({ styleNotes: "あ" })} />);
    rerender(<VoiceDesignForm {...props} value={design({ styleNotes: "" })} />);
    expect(screen.getByLabelText(/話しぶりの追加要望/)).toBeTruthy();
  });
});

describe("Voice Design delivery notes", () => {
  it("validates the length at the commit boundary only, with the approved sentence", () => {
    expect(baselineInputError(design({ styleNotes: "あ".repeat(601) }), "台詞")).toEqual({ message: "話しぶりの追加要望は600文字以内で入力してください。", field: "styleNotes" });
    expect(baselineInputError(design({ styleNotes: "あ".repeat(600) }), "台詞")).toBeNull();
    expect(baselineInputError(design({ notes: "あ".repeat(601), styleNotes: "あ".repeat(601) }), "台詞")?.field).toBe("notes");
  });

  it("lets two full 600-character notes through (their combined caption passes 1000 characters) and sends it with the design", async () => {
    const full = design({ notes: "あ".repeat(600), styleNotes: "い".repeat(600) });
    expect(baselineInputError(full, "台詞")).toBeNull();
    const generate = vi.fn().mockResolvedValue(true);
    const report = vi.fn();
    await generateBaseline(full, "台詞", 1, { speechRate: 1 }, generate, report);
    expect(report).not.toHaveBeenCalled();
    expect(generate.mock.calls[0][0].length).toBeGreaterThan(1000);
    expect(generate.mock.calls[0][3].voiceDesign).toBe(full);
  });

  it("words the notes length error by generation (V8 on v5)", () => {
    const long = design({ notes: "あ".repeat(601) });
    expect(baselineInputError(long, "台詞")).toEqual({ message: "追加要望・備考は600文字以内で入力してください。", field: "notes" });
    expect(baselineInputError(long, "台詞", true)).toEqual({ message: "声の特徴の追加要望は600文字以内で入力してください。", field: "notes" });
  });

  it("appends them to the single v4.1 caption and counts as input", () => {
    expect(voiceDesignKeywords(design({ notes: "かすれ", styleNotes: "ゆっくり" }))).toBe("20代の声。かすれ。ゆっくり。");
    expect(voiceDesignKeywords(design({ styleNotes: "" }))).toBe("20代の声。");
    expect(hasVoiceDesignInput({ ...emptyVoiceDesign(), styleNotes: "ゆっくり" })).toBe(true);
    expect(normalizeVoiceDesign({ styleNotes: "ゆっくり" }).styleNotes).toBe("ゆっくり");
    expect("styleNotes" in normalizeVoiceDesign({ notes: "a" })).toBe(false);
  });

  it("applies an AI suggestion to an empty field only and marks it", () => {
    const merged = mergeVoiceDesignSuggestion(emptyVoiceDesign(), { ...emptyVoiceDesign(), styleNotes: "ゆっくり" }, new Set());
    expect(merged.next.styleNotes).toBe("ゆっくり");
    expect(merged.applied.has("styleNotes")).toBe(true);
    const kept = mergeVoiceDesignSuggestion({ ...emptyVoiceDesign(), styleNotes: "自分の文" }, { ...emptyVoiceDesign(), styleNotes: "ゆっくり" }, new Set());
    expect(kept.next.styleNotes).toBe("自分の文");
    expect(kept.applied.has("styleNotes")).toBe(false);
  });

  it("drops a proposed free field that only restates the final selects, on v4.1 and v5 alike", () => {
    const proposal = { ...emptyVoiceDesign(), pitch: "低い", style: "落ち着いた", notes: "低い声。かすれ気味", styleNotes: "落ち着いた話し方、ゆっくり" };
    const merged = mergeVoiceDesignSuggestion(emptyVoiceDesign(), proposal, new Set());
    expect(merged.next.notes).toBe("かすれ気味");
    expect(merged.next.styleNotes).toBe("ゆっくり");
  });

  it("judges against the final select values, so a kept user select decides", () => {
    const current = { ...emptyVoiceDesign(), pitch: "高い" };
    const proposal = { ...emptyVoiceDesign(), pitch: "低い", notes: "低い声。" };
    const merged = mergeVoiceDesignSuggestion(current, proposal, new Set());
    expect(merged.next.pitch).toBe("高い");
    expect(merged.next.notes).toBe("低い声。");
  });

  it("treats a free field emptied by the removal as not proposed: value and marker stay", () => {
    const current = { ...emptyVoiceDesign(), notes: "前の提案", styleNotes: "前の話しぶり" };
    const proposal = { ...emptyVoiceDesign(), pitch: "低い", style: "穏やか", notes: "低い声。", styleNotes: "穏やかな話し方" };
    const merged = mergeVoiceDesignSuggestion(current, proposal, new Set(["notes", "styleNotes"]));
    expect(merged.next.notes).toBe("前の提案");
    expect(merged.next.styleNotes).toBe("前の話しぶり");
    expect(merged.applied.has("notes")).toBe(false);
    expect(merged.applied.has("styleNotes")).toBe(false);
  });

  it("sends only the selects that are set", () => {
    expect(currentSelectsPayload({ ...emptyVoiceDesign(), pitch: "低い", qualities: ["かすれた"], notes: "x" })).toEqual({ pitch: "低い", qualities: ["かすれた"] });
    expect(currentSelectsPayload(emptyVoiceDesign())).toEqual({});
  });
});

const model = (changes: Record<string, unknown>) =>
  ({
    baselineSpeechRate: 1,
    setBaselineSpeechRate: vi.fn(),
    supportsRuntimeCfg: true,
    voiceDesignTextCfg: 3,
    setVoiceDesignTextCfg: vi.fn(),
    voiceDesignCaptionCfg: 3,
    setVoiceDesignCaptionCfg: vi.fn(),
    voiceDesignStyleCfg: 5,
    setVoiceDesignStyleCfg: vi.fn(),
    voiceDesignTagCfg: 5,
    setVoiceDesignTagCfg: vi.fn(),
    emotionVoiceCfg: 4.5,
    setEmotionVoiceCfg: vi.fn(),
    emotionStyleCfg: 6,
    setEmotionStyleCfg: vi.fn(),
    emotionTagCfg: 6,
    setEmotionTagCfg: vi.fn(),
    expressionControl: "emoji",
    ...changes,
  }) as unknown as CharactersViewModel;
const labelsOf = (names: string[]) => names.filter((name) => screen.queryByText(name));

describe("Voice Design guidance sliders by step", () => {
  const step2 = ["基準話速", "台詞への追従", "声の指定への追従", "基準ボイスへの追従", "スタイル指定への追従", "タグへの追従"];
  it("step 2 hides 基準ボイスへの追従 and adds style and tag guidance on v5", () => {
    const { rerender } = render(<VoiceDesignGenerationControls model={model({})} />);
    expect(labelsOf(step2)).toEqual(["基準話速", "台詞への追従", "声の指定への追従"]);
    rerender(<VoiceDesignGenerationControls model={model({ expressionControl: "tags" })} />);
    expect(labelsOf(step2)).toEqual(["基準話速", "台詞への追従", "声の指定への追従", "スタイル指定への追従", "タグへの追従"]);
    rerender(<VoiceDesignGenerationControls model={model({ expressionControl: "tags", supportsRuntimeCfg: false })} />);
    expect(labelsOf(step2)).toEqual(["基準話速"]);
  });

  it("step 3 shows the baseline follow slider, plus style and tag on v5, none without runtime CFG", () => {
    const names = ["基準ボイスへの追従", "スタイル指定への追従", "タグへの追従", "台詞への追従"];
    const { rerender, container } = render(<VoiceDesignEmotionControls model={model({})} />);
    expect(labelsOf(names)).toEqual(["基準ボイスへの追従"]);
    rerender(<VoiceDesignEmotionControls model={model({ expressionControl: "tags" })} />);
    expect(labelsOf(names)).toEqual(["基準ボイスへの追従", "スタイル指定への追従", "タグへの追従"]);
    rerender(<VoiceDesignEmotionControls model={model({ supportsRuntimeCfg: false })} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("step-3 slider reset", () => {
  it("returns to the current baseline's value after the baseline changes", () => {
    const { rerender } = render(<VoiceDesignEmotionControls model={model({ baselineCandidateId: "a", emotionVoiceCfg: 4.5 })} />);
    const setter = vi.fn();
    rerender(<VoiceDesignEmotionControls model={model({ baselineCandidateId: "b", emotionVoiceCfg: 2.5, setEmotionVoiceCfg: setter })} />);
    fireEvent.contextMenu(screen.getByRole("slider"));
    expect(setter).toHaveBeenCalledWith(2.5);
  });
});

describe("step-3 guidance defaults", () => {
  const hook = (tags: boolean, baselineId: string | null, baselineVoiceCfg?: number) => renderHook((props: { id: string | null; cfg?: number }) => useEmotionGuidance({ baselineId: props.id, tags, baselineVoiceCfg: props.cfg, fallbackVoiceCfg: 5 }), { initialProps: { id: baselineId, cfg: baselineVoiceCfg } });

  it("follows the selected baseline's stored value on v4.1, falls back, and resets when the baseline changes", () => {
    const { result, rerender } = hook(false, "a", 4.5);
    expect(result.current.emotionVoiceCfg).toBe(4.5);
    act(() => result.current.setEmotionVoiceCfg(7));
    expect(result.current.emotionVoiceCfg).toBe(7);
    rerender({ id: "b", cfg: 2.5 });
    expect(result.current.emotionVoiceCfg).toBe(2.5);
    rerender({ id: "c", cfg: undefined });
    expect(result.current.emotionVoiceCfg).toBe(5);
  });

  it("starts at 3, 6 and 6 on v5 whatever the baseline stored", () => {
    const { result } = hook(true, "a", 4.5);
    expect([result.current.emotionVoiceCfg, result.current.emotionStyleCfg, result.current.emotionTagCfg]).toEqual([3, 6, 6]);
    act(() => result.current.setEmotionTagCfg(2));
    expect(result.current.emotionTagCfg).toBe(2);
    expect(result.current.emotionStyleCfg).toBe(6);
  });
});

const v5 = {
  expressionControl: "tags" as const,
  captionKind: "voice+style" as const,
  cfgScales: [
    { key: "styleCfg", default: 5, scope: "line" as const },
    { key: "tagCfg", default: 5, scope: "line" as const },
    { key: "voiceCaptionCfg", default: 3, scope: "voiceDesign" as const },
  ],
};
const v41 = { expressionControl: "emoji" as const, captionKind: "single" as const, cfgScales: [] };
const wrap =
  (capabilities: typeof v5 | typeof v41) =>
  ({ children }: { children: ReactNode }) => <ModelCapabilitiesContext.Provider value={{ capabilities, selection: undefined }}>{children}</ModelCapabilitiesContext.Provider>;
const controller = (capabilities: typeof v5 | typeof v41, candidates: unknown[] = []) => {
  const onGenerateCandidates = vi.fn().mockResolvedValue(true);
  const project = { ttsSelection: undefined, settings: { textCfg: 3, voiceCfg: 5 }, candidates };
  const params = { project, connection: {}, busy: null, onGenerateCandidates, onSaveVoiceDesign: vi.fn(), onImportVoiceDesignReference: vi.fn(), onClearCandidates: vi.fn(), onNotice: vi.fn(), onStatusNotice: vi.fn(), onBusy: vi.fn() } as unknown as Parameters<typeof useCharacterVoiceDesignController>[0];
  return { onGenerateCandidates, hook: renderHook(() => useCharacterVoiceDesignController(params), { wrapper: wrap(capabilities) }) };
};

describe("Voice Design requests", () => {
  it("v5 baseline sends the style and tag scales; v4.1 sends neither", async () => {
    const five = controller(v5);
    act(() => five.hook.result.current.setVoiceDesignValue({ qualities: [], notes: "落ち着いた声", styleNotes: "ゆっくり" }));
    act(() => five.hook.result.current.setVoiceDesignTagCfg(7));
    await act(async () => void (await five.hook.result.current.generate()));
    expect(five.onGenerateCandidates.mock.calls[0][3]).toMatchObject({ kind: "baseline", styleCfg: 5, tagCfg: 7, captionCfg: 3, voiceDesign: { styleNotes: "ゆっくり" } });
    const four = controller(v41);
    act(() => four.hook.result.current.setVoiceDesignValue({ qualities: [], notes: "落ち着いた声" }));
    await act(async () => void (await four.hook.result.current.generate()));
    expect(four.onGenerateCandidates.mock.calls[0][3]).not.toHaveProperty("styleCfg");
    expect(four.onGenerateCandidates.mock.calls[0][3]).not.toHaveProperty("tagCfg");
  });

  it("emotion settings carry the step-3 values per generation", () => {
    const baseline = [{ id: "b1", kind: "baseline", voiceCfg: 4.5 }];
    const four = controller(v41, baseline);
    act(() => four.hook.result.current.setBaselineCandidateId("b1"));
    expect(four.hook.result.current.emotionGenerationSettings).toEqual({ speechRate: 1, textCfg: 3, voiceCfg: 5, captionCfg: 3, emotionVoiceCfg: 4.5 });
    const five = controller(v5, baseline);
    act(() => five.hook.result.current.setBaselineCandidateId("b1"));
    act(() => five.hook.result.current.setEmotionStyleCfg(8));
    expect(five.hook.result.current.emotionGenerationSettings).toMatchObject({ emotionVoiceCfg: 3, styleCfg: 8, tagCfg: 6 });
  });
});
