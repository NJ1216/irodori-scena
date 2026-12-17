import { aiJobInputFailure, candidateInputFailure } from "./api-input-errors";
import { ApiConnectionError, ApiError, apiFailureKind } from "./api-error";
function errorDetailMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((issue) => {
        if (!issue || typeof issue !== "object") return "";
        const entry = issue as { loc?: unknown; msg?: unknown };
        const location = Array.isArray(entry.loc) ? entry.loc.slice(1).join(" → ") : "";
        const message = typeof entry.msg === "string" ? entry.msg : "";
        return location && message ? `${location}: ${message}` : message;
      })
      .filter(Boolean);
    if (messages.length) return messages.join(" / ");
  }
  if (detail && typeof detail === "object") {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string" && message.trim()) return message;
  }
  return fallback;
}
function codedApiFailure(code: string | undefined, technicalDetail: string): string | null {
  const capabilityCodes = new Set(["tts_model_unsupported_voice_design", "tts_model_unsupported_combined_voice_design", "voice_design_sample_too_long", "voice_design_clip_too_long", "voice_caption_too_long", "style_caption_too_long"]);
  if (code && capabilityCodes.has(code)) return technicalDetail;
  if (code && ["project_revision_conflict", "render_input_changed", "project_changed", "project_locked"].includes(code)) return technicalDetail;
  if (code === "tts_out_of_memory") return technicalDetail;
  if (code === "operation_conflict") return technicalDetail === "詳細情報はありません。" ? "ほかの処理と重なりました。処理が終わってから、もう一度お試しください。" : technicalDetail;
  return null;
}
function gatewayApiFailure(path: string, technicalDetail: string): string {
  if (path.startsWith("/api/local-llm/")) return technicalDetail === "詳細情報はありません。" ? "oMLX実行基盤の処理を完了できませんでした。もう一度お試しください。" : technicalDetail;
  const summary = path === "/api/characters/profile-suggestion" ? "LLMがキャスト設定の提案を完了できませんでした。" : "AIまたは音声生成サービスがリクエストを完了できませんでした。";
  return technicalDetail === "詳細情報はありません。" ? `${summary} 設定ページを確認してください。` : `${summary} 詳細: ${technicalDetail}`;
}
const LINE_GENERATION_PATH = /^\/api\/lines\/[^/]+\/(generate|regenerate)$/;
const ERROR_TYPE = /^(?:[A-Za-z_][A-Za-z0-9_]*\.)*([A-Z][A-Za-z0-9_]*(?:Error|Exception))\b/;
/**
 * The kind of a failed line generation, without the engine text itself: that text can carry local paths,
 * keys and the line's words, so only an exception type name (safe by its shape) reaches the screen.
 */
function generationFailureDetail(path: string, technicalDetail: string, code?: string): string | null {
  if (!LINE_GENERATION_PATH.test(path) || code) return null;
  if (technicalDetail === "Irodori-TTS worker stopped unexpectedly.") return "音声エンジンが途中で止まりました。もう一度試しても解決しない場合は、アプリを再起動してください。";
  const lines = technicalDetail
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  const type = ERROR_TYPE.exec(lines[lines.length - 1] ?? "")?.[1];
  return type ? `音声の生成に失敗しました。詳細: ${type}。もう一度試しても解決しない場合は、アプリを再起動してください。` : null;
}
function userFacingApiFailure(status: number, technicalDetail: string, path: string, code?: string): string {
  const coded = codedApiFailure(code, technicalDetail);
  if (coded) return coded;
  if (status === 422 && path.startsWith("/api/pronunciation-dictionary")) return technicalDetail;
  if (status === 400 || status === 422) return "入力内容を確認して、もう一度お試しください。";
  if (status === 401 || status === 403) return "接続設定またはAPIキーを確認してください。";
  if (status === 404) return "対象が見つかりません。画面を開き直して、もう一度お試しください。";
  if (status === 409) return "ほかの処理と重なりました。処理が終わってから、もう一度お試しください。";
  if (status === 413) return "選択したファイルが大きすぎます。ファイルサイズを確認してください。";
  if (status === 429) return "短時間に処理が集中しています。少し待ってから、もう一度お試しください。";
  if ([502, 503, 504].includes(status)) return gatewayApiFailure(path, technicalDetail);
  if (status >= 500) return generationFailureDetail(path, technicalDetail, code) ?? "アプリ内の処理で問題が発生しました。もう一度試しても解決しない場合は、アプリを再起動してください。";
  return "処理を完了できませんでした。もう一度お試しください。";
}
/** The message of a caught value: an Error's message, a duck-typed `{ message }`, or the value as text. */
export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  const message = (error as { message?: unknown } | null | undefined)?.message;
  return typeof message === "string" ? message : String(error);
}

export function serviceConnectionFailure(error: unknown): Error {
  console.error("[SCENA API] service connection failed", error);
  return new ApiConnectionError("アプリのサービスに接続できません。アプリを開き直して、もう一度お試しください。");
}
export function responseFailure(status: number, body: { detail?: unknown }, path: string, method = "GET"): Error {
  const technicalDetail = errorDetailMessage(body.detail, "詳細情報はありません。");
  const errorCode = body.detail && typeof body.detail === "object" && !Array.isArray(body.detail) ? (body.detail as { code?: unknown }).code : undefined;
  const logDetail = status >= 500 && LINE_GENERATION_PATH.test(path) ? "internal generation error" : technicalDetail;
  console.error(`[SCENA API] ${method} ${path} failed (${status}): ${logDetail}`);
  const inputFailure = path === "/api/ai/jobs" && status === 422 ? aiJobInputFailure(body.detail) : (path === "/api/characters/candidates" || path === "/api/characters/voice-design/save") && status === 422 ? candidateInputFailure(body.detail) : null;
  const code = typeof errorCode === "string" ? errorCode : undefined;
  return new ApiError(inputFailure ?? userFacingApiFailure(status, technicalDetail, path, code), status, body.detail, code, apiFailureKind(path, method, status, body.detail));
}
