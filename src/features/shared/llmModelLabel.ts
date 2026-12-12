import { useSyncExternalStore } from "react";
import type { LlmConnection, LlmRegistry } from "../../types";
import { modelRegistryCache } from "./modelRegistryCache";

/**
 * The name to show a person for a model ID. SCENA's built-in models are registered under an internal ID
 * (for a folder-registered model, `external-<hash>`), so they show the registry card's display name, the
 * same name as the settings model list. Ollama, LM Studio and OpenAI-compatible models keep their own
 * model name. With no matching card the raw ID is shown; the result is never blank for a non-empty ID.
 * Pass no provider to resolve a bare ID (for example a usage history row that did not record one).
 */
export function llmModelDisplayName(modelId: string, provider: LlmConnection["provider"] | undefined, registry: LlmRegistry | null): string {
  if (!modelId || provider === "ollama" || provider === "lmstudio" || provider === "openai") return modelId;
  const builtIn = new Set(registry?.endpoints.filter((endpoint) => endpoint.provider === "scena-local").map((endpoint) => endpoint.id));
  const card = registry?.cards.find((item) => item.modelId === modelId && builtIn.has(item.endpointId));
  return card?.displayName.trim() || modelId;
}

/** Re-renders when the shared LLM registry cache is replaced, so no extra fetch is needed. */
export function useLlmRegistry(): LlmRegistry | null {
  return useSyncExternalStore(modelRegistryCache.subscribe, modelRegistryCache.llm);
}

export function useLlmModelDisplayName(connection: Pick<LlmConnection, "provider" | "model">): string {
  return llmModelDisplayName(connection.model, connection.provider, useLlmRegistry());
}

export function useLlmModelNameResolver(): (modelId: string) => string {
  const registry = useLlmRegistry();
  return (modelId) => llmModelDisplayName(modelId, undefined, registry);
}
