import type { ReactNode } from "react";
import { ModelCapabilitiesContext, type RegistryCapabilities } from "./ModelCapabilitiesContext";

export type ExpressionMode = "emoji" | "tags";

export const capabilitiesFor = (expressionControl: ExpressionMode) => ({ expressionControl, captionKind: "single", cfgScales: [], supportsRuntimeCfg: true }) as unknown as RegistryCapabilities;

/** Renders children under a model that uses the given expression control, as the script editor sees it. */
export const withMode = (mode: ExpressionMode, children: ReactNode) => <ModelCapabilitiesContext.Provider value={{ capabilities: capabilitiesFor(mode), selection: undefined }}>{children}</ModelCapabilitiesContext.Provider>;
