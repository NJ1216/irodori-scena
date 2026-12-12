import type { LlmCard, LlmCardDeletion, LlmConnection, LlmEndpoint, LlmRegistry, LlmTestJob, OmlxRuntimeStatus } from "./types";
import { request, sendJson } from "./api-core";
export type RecommendedLlmModel = { tier: "31b" | "26b-a4b" | "26b-a4b-72e" | "e4b"; repoId: string; revision: string; variant: string | null; displayName: string; downloadBytes: number; installed: boolean };
export type RecommendedLlm = { tier: "31b" | "26b-a4b" | "26b-a4b-72e" | "e4b" | null; model: RecommendedLlmModel | null };
export type HfGgufVariant = { id: string; quantization: string; files: string[]; shardCount: number; downloadSizeBytes: number };
type LlamaCppRuntimeStatus = { engine: "llama.cpp"; version: string; backend: "cuda" | "cpu"; ready: boolean; path: string | null; job: { state: string; downloadedBytes?: number; totalBytes?: number; error?: string } };
export const llmApi = {
  llmRegistry: () => request<LlmRegistry>("/api/llm/registry"),
  createLlmEndpoint: (value: { provider: LlmConnection["provider"]; displayName: string; baseUrl: string; credential?: string }) => sendJson<LlmEndpoint>("POST", "/api/llm/endpoints", value),
  discoverLlmEndpointModels: (id: string) => request<{ models: string[] }>(`/api/llm/endpoints/${encodeURIComponent(id)}/models`),
  saveLlmEndpointCredential: (id: string, credential: string) => sendJson<LlmEndpoint>("PUT", `/api/llm/endpoints/${encodeURIComponent(id)}/credential`, { credential }),
  deleteLlmEndpointCredential: (id: string) =>
    request<LlmEndpoint>(`/api/llm/endpoints/${encodeURIComponent(id)}/credential`, {
      method: "DELETE",
    }),
  deleteLlmEndpoint: (id: string) => request<LlmRegistry>(`/api/llm/endpoints/${encodeURIComponent(id)}`, { method: "DELETE" }),
  createLlmCard: (value: { endpointId: string; modelId: string; displayName?: string; source?: string }) => sendJson<LlmCard>("POST", "/api/llm/cards", value),
  inspectRemoteLlmModels: (value: { provider: "ollama" | "lmstudio" | "openai"; baseUrl: string; credential?: string }) => sendJson<{ models: string[] }>("POST", "/api/llm/remote/models", value),
  createRemoteLlmSetting: (value: { provider: "ollama" | "lmstudio" | "openai"; baseUrl: string; modelId: string; credential?: string }) => sendJson<{ registry: LlmRegistry; card: LlmCard }>("POST", "/api/llm/remote/settings", value),
  updateLlmCard: (cardId: string, value: { displayName: string; settings: LlmCard["settings"] }) => sendJson<LlmCard>("PATCH", `/api/llm/cards/${encodeURIComponent(cardId)}`, value),
  startLlmCardTest: (cardId: string) => request<LlmTestJob>(`/api/llm/cards/${encodeURIComponent(cardId)}/tests`, { method: "POST" }),
  llmCardTest: (jobId: string) => request<LlmTestJob>(`/api/llm/tests/${encodeURIComponent(jobId)}`),
  cancelLlmCardTest: (jobId: string) => request<LlmTestJob>(`/api/llm/tests/${encodeURIComponent(jobId)}/cancel`, { method: "POST" }),
  setDefaultLlmCard: (id: string) => request<LlmRegistry>(`/api/llm/cards/${encodeURIComponent(id)}/default`, { method: "PUT" }),
  deleteLlmCard: (id: string) => request<LlmCardDeletion>(`/api/llm/cards/${encodeURIComponent(id)}`, { method: "DELETE" }),
  searchHuggingFace: (query: string, filters: string[] = [], order: "downloads" | "likes" | "name" | "default" = "downloads") =>
    request<{
      models: Array<{
        repoId: string;
        publisher: string;
        revision: string;
        displayName: string;
        downloads: number;
        ggufVariants?: HfGgufVariant[];
        gated: boolean;
        compatibility: "mlx" | "gguf" | "unknown" | "incompatible";
        warning: string | null;
        downloadSizeBytes: number | null;
        inferredTags: Array<{
          kind: "family" | "parameters" | "quantization" | "purpose" | "role" | "compatibility";
          value: string;
        }>;
      }>;
    }>(`/api/llm/huggingface/search?${new URLSearchParams({ q: query, filters: JSON.stringify(filters), order })}`),
  huggingFaceMetadata: (repositories: Array<{ repoId: string; revision: string }>) => sendJson<{ models: Array<{ repoId: string; downloadSizeBytes: number | null; ggufVariants?: HfGgufVariant[] }> }>("POST", "/api/llm/huggingface/metadata", { repositories }),
  huggingFaceTokenStatus: () => request<{ hasToken: boolean }>("/api/llm/huggingface/token"),
  recommendedLlmModel: () => request<RecommendedLlm>("/api/llm/recommended-model"),
  saveHuggingFaceToken: (token: string) => sendJson<{ hasToken: boolean }>("PUT", "/api/llm/huggingface/token", { token }),
  huggingFaceGgufVariants: (repoId: string) => request<{ repoId: string; revision: string; variants: HfGgufVariant[] }>(`/api/llm/huggingface/${repoId.split("/").map(encodeURIComponent).join("/")}/gguf-variants`),
  downloadHuggingFace: (repoId: string, variant?: string) => sendJson<{ id: string; cardId?: string; state: string }>("POST", "/api/llm/huggingface/downloads", { repoId, variant }),
  huggingFaceDownload: (id: string) =>
    request<{
      preparation?: { state: string; stage?: string | null; errorCategory?: string | null; message: string; downloadedBytes: number; totalBytes: number };
      id: string;
      cardId?: string;
      state: string;
      downloadedBytes: number;
      totalBytes: number;
      currentFile?: string;
      error?: string;
      errorCategory?: string;
    }>(`/api/llm/huggingface/downloads/${encodeURIComponent(id)}`),
  cancelHuggingFaceDownload: (id: string) => request(`/api/llm/huggingface/downloads/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  prepareModelRuntime: (id: string, options: { runtimeId?: string; tag?: string }) => sendJson("POST", `/api/llm/cards/${encodeURIComponent(id)}/runtime`, options),
  cancelModelRuntime: (id: string) => request(`/api/llm/cards/${encodeURIComponent(id)}/runtime/cancel`, { method: "POST" }),
  omlxRuntime: () => request<{ state: string; message: string; ready: boolean; fingerprint: string }>("/api/local-llm/runtime"),
  installOmlxRuntime: () =>
    request<{ state: string; message: string; ready: boolean; fingerprint: string }>("/api/local-llm/runtime/install", {
      method: "POST",
    }),
  cancelOmlxRuntime: () =>
    request<{ state: string; message: string; ready: boolean; fingerprint: string }>("/api/local-llm/runtime/cancel", {
      method: "POST",
    }),
  llamaCppRuntime: (backend?: "cuda" | "cpu") => request<LlamaCppRuntimeStatus>(`/api/local-llm/llama-cpp/runtime${backend ? `?backend=${backend}` : ""}`),
  installLlamaCppRuntime: (backend?: "cuda" | "cpu") => sendJson("POST", "/api/local-llm/llama-cpp/runtime/install", { backend }),
  cancelLlamaCppRuntime: () => request("/api/local-llm/llama-cpp/runtime/cancel", { method: "POST" }),
  deleteLlamaCppRuntime: (backend: "cuda" | "cpu") => request(`/api/local-llm/llama-cpp/runtime/${backend}`, { method: "DELETE" }),
  selectLlamaCppRuntime: (backend: "cuda" | "cpu") => sendJson<LlamaCppRuntimeStatus>("PUT", "/api/local-llm/llama-cpp/runtime/selection", { backend }),
  omlxRuntimes: () => request<OmlxRuntimeStatus>("/api/local-llm/runtimes"),
  omlxReleases: () =>
    request<{
      repository: string;
      releases: Array<{ tag: string; name: string; prerelease: boolean; publishedAt: string | null }>;
    }>("/api/local-llm/runtime-releases"),
  installOmlxRuntimeVersion: (tag?: string) => sendJson<OmlxRuntimeStatus>("POST", "/api/local-llm/runtimes/install", { tag: tag ?? null }),
  activateOmlxRuntime: (id: string) =>
    request<OmlxRuntimeStatus>(`/api/local-llm/runtimes/${encodeURIComponent(id)}/activate`, {
      method: "POST",
    }),
  deleteOmlxRuntime: (id: string) =>
    request<OmlxRuntimeStatus>(`/api/local-llm/runtimes/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  mtpAsset: () =>
    request<{
      installed: boolean;
      diskBytes: number;
      cancelable: boolean;
      draftRepo: string;
      draftRevision: string;
      download: { id: string; state: string; downloadedBytes: number; totalBytes: number } | null;
    }>("/api/llm/mtp"),
  downloadMtpAsset: () => request<{ id: string | null; state: string }>("/api/llm/mtp/download", { method: "POST" }),
  cancelMtpAsset: (id: string) => request(`/api/llm/mtp/download/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  scanExternalLlmModels: (path: string) =>
    sendJson<{
      models: Array<{
        id: string;
        displayName: string;
        path: string;
        inferredTags: Array<{
          kind: "family" | "parameters" | "quantization" | "purpose" | "role" | "compatibility";
          value: string;
        }>;
      }>;
      limited: boolean;
      ggufFound: boolean;
    }>("POST", "/api/llm/external/scan", { path }),
  registerExternalLlmModel: (path: string) => sendJson<{ card: LlmCard }>("POST", "/api/llm/external/register", { path }),
};
