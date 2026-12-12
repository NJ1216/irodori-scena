import { afterEach, expect, it, vi } from "vitest";
import { CANCEL_KEY_HEADER, sendCancellableLlm } from "./api-inline-llm";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("sends a cancel key and, on abort, ends the request and asks the server to stop that key", async () => {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      calls.push({ url: String(url), init });
      if (String(url).includes("/cancel")) return Promise.resolve(Response.json({ ok: true }));
      return new Promise((_resolve, reject) => init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
    }),
  );
  const controller = new AbortController();
  const pending = sendCancellableLlm("/api/drafts/theme-suggestion", { theme: "案" }, controller.signal);
  await vi.waitFor(() => expect(calls).toHaveLength(1));
  const key = new Headers(calls[0].init?.headers).get(CANCEL_KEY_HEADER);
  expect(key).toMatch(/^inline_[A-Za-z0-9]{8,64}$/);
  controller.abort();
  await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  await vi.waitFor(() => expect(calls).toHaveLength(2));
  expect(calls[1].url).toContain(`/api/llm/inline/${key}/cancel`);
  expect(calls[1].init?.method).toBe("POST");
});

it("sends no cancel key and no cancel request without a signal", async () => {
  const fetch = vi.fn(async () => Response.json({ theme: "案" }));
  vi.stubGlobal("fetch", fetch);
  await expect(sendCancellableLlm("/api/drafts/theme-suggestion", {})).resolves.toEqual({ theme: "案" });
  expect(fetch).toHaveBeenCalledOnce();
  const init = (fetch.mock.calls[0] as unknown as [string, RequestInit])[1];
  expect(new Headers(init.headers).get(CANCEL_KEY_HEADER)).toBeNull();
});
