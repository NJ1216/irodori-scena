import { readFileAsBase64, request, sendJson } from "./api-core";
import type { LoraAsset, LoraAssetUsage, LoraDataset, LoraJob, LoraStart, LoraStatus } from "./types/lora";
export const loraApi = {
  status: () => request<LoraStatus>("/api/lora/status"),
  adapters: (includeArchived = false) => request<LoraAsset[]>(includeArchived ? "/api/lora/adapters?includeArchived=true" : "/api/lora/adapters"),
  archivedAdapters: () => request<LoraAsset[]>("/api/lora/adapters/archived"),
  adapterUsage: (id: string) => request<LoraAssetUsage>(`/api/lora/adapters/${encodeURIComponent(id)}/usage`),
  deleteAdapter: (id: string) => request<LoraAsset>(`/api/lora/adapters/${encodeURIComponent(id)}`, { method: "DELETE" }),
  restoreAdapter: (id: string) => request<LoraAsset>(`/api/lora/adapters/${encodeURIComponent(id)}/restore`, { method: "POST" }),
  updateAdapter: (id: string, payload: { name: string; memo: string }) => sendJson<LoraAsset>("PATCH", `/api/lora/adapters/${encodeURIComponent(id)}`, payload),
  jobs: () => request<LoraJob[]>("/api/lora/jobs"),
  job: (id: string) => request<LoraJob>(`/api/lora/jobs/${encodeURIComponent(id)}`),
  cancel: (id: string) => request<LoraJob>(`/api/lora/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  start: (payload: LoraStart) => sendJson<LoraJob>("POST", "/api/lora/jobs", payload),
  folderInputs: (path: string) => sendJson<LoraDataset>("POST", "/api/lora/inputs/folder", { path }),
  async inputs(files: File[]) {
    const encoded = await Promise.all(files.map(async (file) => ({ name: file.name, dataBase64: await readFileAsBase64(file) })));
    return sendJson<LoraDataset>("POST", "/api/lora/inputs", { files: encoded });
  },
  importAdapter: (payload: { path: string; name: string; memo: string; baseModelRepo: string; baseModelRevision: string }) => sendJson<LoraAsset>("POST", "/api/lora/adapters/import", payload),
};
