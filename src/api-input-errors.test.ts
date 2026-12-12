import { afterEach, expect, it, vi } from "vitest";
import { api } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("maps a length refusal of a voice design save to the same message", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const detail = [{ loc: ["body", "voice_keywords"], type: "string_too_long", msg: "String should have at most 1000 characters" }];
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 422, json: async () => ({ detail }) }));
  await expect(api.saveVoiceDesign({ baselineCandidateId: "b", emotionCandidateIds: {}, name: "彩", profile: "", voiceKeywords: "あ", voiceDesign: { qualities: [], notes: "" } })).rejects.toThrow("声の指定が長すぎます。補足メモなどを短くしてから、もう一度お試しください。");
});

it.each([[[{ loc: ["body", "keywords"], type: "string_too_long", msg: "String should have at most 1000 characters" }]], [[{ loc: ["body"], type: "value_error", msg: "Value error, keywords must be at most 1000 characters without a voice design." }]]])(
  "maps a length refusal of a candidate request to the existing voice-description message",
  async (detail) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 422, json: async () => ({ detail }) }));
    await expect(api.candidates("あ", 1, "台詞")).rejects.toThrow("声の指定が長すぎます。補足メモなどを短くしてから、もう一度お試しください。");
  },
);

it.each([
  [[{ loc: ["body", "theme"], type: "string_too_short", input: "" }], "テーマ／状況を入力してください。短い言葉でも構いません。"],
  [[{ loc: ["body", "theme"], type: "string_too_long" }], "テーマ／状況は4000文字以内で入力してください。"],
  [[{ loc: ["body"], type: "value_error", msg: "Value error, performance_gap_min must not exceed performance_gap_max" }], "間の最小値は最大値以下にしてください。"],
  ["既定のLLMモデルを接続ページで選択してください。", "設定ページで既定のLLMモデルを選択してください。"],
  [[{ loc: ["body", "unknown_internal"], msg: "private detail" }], "入力内容を確認して、もう一度お試しください。"],
])("shows actionable AI input errors without exposing raw details", async (detail, expected) => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 422, json: async () => ({ detail }) }));
  await expect(api.startAiJob({ mode: "draft" })).rejects.toThrow(expected);
});
