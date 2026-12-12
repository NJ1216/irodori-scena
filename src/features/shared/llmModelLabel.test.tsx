import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { LlmConnection, LlmRegistry } from "../../types";
import type { DraftComposerState } from "../studio/types";
import { DraftContentFields } from "../draft/DraftComposerForm";
import { llmModelDisplayName } from "./llmModelLabel";
import { modelRegistryCache } from "./modelRegistryCache";

vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    disconnect() {}
  },
);

const FOLDER_ID = "external-9df8c056fd57fe3c72b0f046";
const registry = {
  version: 1,
  defaultCardId: "c1",
  endpoints: [
    { id: "scena", provider: "scena-local", displayName: "SCENA", baseUrl: "http://scena.local/v1", hasCredential: false },
    { id: "ollama", provider: "ollama", displayName: "Ollama", baseUrl: "http://127.0.0.1:11434/v1", hasCredential: false },
  ],
  cards: [
    { id: "c1", endpointId: "scena", modelId: FOLDER_ID, displayName: "Qwen3.5 35B A3B", source: "external" },
    { id: "c2", endpointId: "ollama", modelId: "llama3", displayName: "Registry Llama", source: "remote" },
  ],
} as unknown as LlmRegistry;

describe("llmModelDisplayName", () => {
  it("shows the card name for a folder-registered built-in model", () => {
    expect(llmModelDisplayName(FOLDER_ID, "scena-local", registry)).toBe("Qwen3.5 35B A3B");
    expect(llmModelDisplayName(FOLDER_ID, undefined, registry)).toBe("Qwen3.5 35B A3B");
  });
  it("keeps the model name for external providers", () => {
    expect(llmModelDisplayName("llama3", "ollama", registry)).toBe("llama3");
    expect(llmModelDisplayName("gpt-x", "openai", registry)).toBe("gpt-x");
  });
  it("falls back to the raw ID without a matching card or registry", () => {
    expect(llmModelDisplayName("external-missing", "scena-local", registry)).toBe("external-missing");
    expect(llmModelDisplayName(FOLDER_ID, "scena-local", null)).toBe(FOLDER_ID);
    expect(llmModelDisplayName("", "scena-local", registry)).toBe("");
  });
});

describe("AI script footer model label", () => {
  afterEach(() => modelRegistryCache.reset());
  const composer = {
    selectedIds: [],
    minutes: 3,
    theme: "テーマ",
    castSettings: {},
    simultaneousCues: false,
    overlappingSpeech: false,
    performance: { speechRateMin: 0.85, speechRateMax: 1.15, speechRateByCharacter: false, expressionIntensity: 0.5, emojiEnabled: false, allowedEmojis: [] },
  } as unknown as DraftComposerState;
  const show = (connection: Partial<LlmConnection>) =>
    render(
      <DraftContentFields
        composer={composer}
        connection={{ provider: "scena-local", model: "", ...connection } as LlmConnection}
        generating={false}
        suggestingTheme={false}
        themeRun={{ mode: null, landed: false, onCancel: () => undefined }}
        onChange={() => undefined}
        onSuggestTheme={() => undefined}
        onGenerate={() => undefined}
      />,
    );

  it("shows the card name for a folder-registered model", () => {
    modelRegistryCache.setLlm(registry);
    show({ model: FOLDER_ID });
    expect(screen.getByText("SCENA内蔵LLM · Qwen3.5 35B A3B")).toBeInTheDocument();
  });
  it("shows the model for an external provider", () => {
    modelRegistryCache.setLlm(registry);
    show({ provider: "ollama", model: "llama3" });
    expect(screen.getByText("Ollama（ローカル） · llama3")).toBeInTheDocument();
  });
  it("shows the ID when no card matches", () => {
    modelRegistryCache.setLlm(registry);
    show({ model: "external-missing" });
    expect(screen.getByText("SCENA内蔵LLM · external-missing")).toBeInTheDocument();
  });
});
