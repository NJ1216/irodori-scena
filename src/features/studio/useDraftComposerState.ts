import { useState } from "react";
import type { DraftComposerState } from "./types";
import { IRODORI_EMOJI_PALETTE } from "../shared/studio-utils";
import { DEFAULT_AI_SPEECH_RATE_RANGE } from "../shared/ModelCapabilitiesContext";

const initialDraftComposer: DraftComposerState = {
  selectedIds: [],
  minutes: 3,
  theme: "",
  apiKey: "",
  provider: "ollama",
  baseUrl: "",
  model: "",
  castSettings: {},
  simultaneousCues: true,
  overlappingSpeech: true,
  performance: {
    speechRateMin: DEFAULT_AI_SPEECH_RATE_RANGE.min,
    speechRateMax: DEFAULT_AI_SPEECH_RATE_RANGE.max,
    gapMin: -2,
    gapMax: 5,
    allowedEmojis: IRODORI_EMOJI_PALETTE.map(([emoji]) => emoji),
  },
};

export function useDraftComposerState() {
  return useState<DraftComposerState>(initialDraftComposer);
}
