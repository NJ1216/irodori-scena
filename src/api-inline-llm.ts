import { request, sendJson } from "./api-core";

export const CANCEL_KEY_HEADER = "X-SCENA-Cancel-Key";

function cancelKey() {
  const random = globalThis.crypto?.randomUUID?.().replace(/-/g, "") ?? `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`;
  return `inline_${random.slice(0, 32)}`;
}

/**
 * POSTs an inline LLM request that the signal can stop. Aborting ends the fetch at once and tells the server to
 * close its LLM connection for this request (server/modules/inline_llm_cancellation.py).
 */
export async function sendCancellableLlm<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  if (!signal) return sendJson<T>("POST", path, body);
  signal.throwIfAborted();
  const key = cancelKey();
  const cancelOnServer = () => void request(`/api/llm/inline/${key}/cancel`, { method: "POST" }).catch(() => undefined);
  signal.addEventListener("abort", cancelOnServer, { once: true });
  try {
    return await sendJson<T>("POST", path, body, { signal, headers: { [CANCEL_KEY_HEADER]: key } });
  } finally {
    signal.removeEventListener("abort", cancelOnServer);
  }
}
