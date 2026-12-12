import { useEffect, useMemo, useSyncExternalStore, type ReactNode } from "react";
import { api } from "../../api";
import type { StudioProject } from "../../types";
import { ModelCapabilitiesContext, type RegistryCapabilities } from "./ModelCapabilitiesContext";
import { modelRegistryCache } from "./modelRegistryCache";

type Selection = StudioProject["ttsSelection"];

/** Follows the cached registry: its selected-model capabilities describe the active model, so a model switch needs no project change. */
function useActiveCapabilities(): RegistryCapabilities | undefined {
  const registry = useSyncExternalStore(modelRegistryCache.subscribe, modelRegistryCache.tts);
  const answered = registry !== null && modelRegistryCache.ttsIsFresh();
  useEffect(() => {
    if (answered) return;
    // A failed request leaves the v4.1 defaults in place; a later registry update still reaches us through the cache.
    void api
      .ttsRegistry()
      .then(modelRegistryCache.setTts)
      .catch(() => undefined);
  }, [answered]);
  return answered ? (registry.selectedModelCapabilities ?? null) : undefined;
}

/** Publishes the selected model's capabilities to the script editor and footer palette. */
export function ModelCapabilitiesProvider({ selection, children }: { selection: Selection; children: ReactNode }) {
  const capabilities = useActiveCapabilities();
  const value = useMemo(() => ({ capabilities, selection }), [capabilities, selection]);
  return <ModelCapabilitiesContext.Provider value={value}>{children}</ModelCapabilitiesContext.Provider>;
}
