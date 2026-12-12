import { vi } from "vitest";
import type { StudioProject } from "../../types";
import { ProjectEditSession } from "./projectEditSession";
import type { useStudioSelectedLineActions } from "./useStudioSelectedLineActions";

// Shared by the selected-line action suites. Each suite keeps its own vi.hoisted mock table and vi.mock calls
// (vitest hoists those per file); this module only holds the project data and the hook model builder.
export const generatedTake = {
  id: "take-1",
  audioUrl: "/line-1.wav",
  seed: 1,
  quality: "fast",
  stageDirection: "",
  createdAt: 1,
} as const;
export const project = {
  version: 1,
  revision: 0,
  id: "project",
  title: "台本",
  characters: [{ id: "cast", name: "キャスト", profile: "", voiceKeywords: "", referenceAudioUrl: "", referenceFile: "", createdAt: 1 }],
  candidates: [],
  scenes: [
    {
      id: "scene-1",
      title: "一",
      lines: [
        {
          id: "line-1",
          text: "一",
          characterId: "cast",
          stageDirection: "",
          takes: [generatedTake],
          selectedTakeId: generatedTake.id,
        },
        { id: "line-2", text: "二", characterId: "cast", stageDirection: "", takes: [], selectedTakeId: null },
      ],
    },
    {
      id: "scene-2",
      title: "二",
      lines: [
        { id: "line-3", text: "三", characterId: "cast", stageDirection: "", takes: [], selectedTakeId: null },
        { id: "line-4", text: "四", characterId: "cast", stageDirection: "", takes: [], selectedTakeId: null },
      ],
    },
  ],
  settings: {
    speechRate: 1,
    steps: 16,
    textCfg: 3,
    voiceCfg: 5,
    seed: 1,
    quality: "fast",
    llmBaseUrl: "",
    llmModel: "",
  },
} as StudioProject;

export function baseModel(): Parameters<typeof useStudioSelectedLineActions>[0] {
  const editSession = new ProjectEditSession(() => {});
  editSession.replace(project);
  return {
    editSession,
    projectRef: editSession.projectRef,
    selectedLineIds: [],
    selectedLineIdsRef: { current: [] },
    busy: null,
    busyRef: { current: null },
    setBusy: vi.fn(),
    setNotice: vi.fn(),
    setStatusNotice: vi.fn(),
    setSelectedLineIds: vi.fn(),
    setSelectionAnchorLineId: vi.fn(),
    setFocusedLineId: vi.fn(),
    setBatchGeneratingLineId: vi.fn(),
    stopRef: { current: vi.fn() },
    autoRenderInProgress: { current: false },
    reconcileAutoRenderQueueRef: { current: vi.fn() },
    runWithAutoRenderPriority: async (action) => action(),
    playSelectedLines: vi.fn(),
    applyGeneratedTake: vi.fn(),
    autoRenderPriorityActive: { current: false },
    continuousPlayback: false,
    playingLineId: null,
    deleteLine: vi.fn(),
    selectedLineGenerationRun: { current: 0 },
    selectedLineGenerationTaskRef: { current: Promise.resolve() },
    selectedLineGenerationCancelRef: { current: vi.fn(async () => {}) },
    selectedLineGenerationPauseRef: { current: vi.fn(async () => async () => {}) },
    selectedLineGenerationBatchRef: { current: null },
    selectedLineGenerationActive: false,
    setSelectedLineGenerationActive: vi.fn(),
    selectedLinePlaybackStopRun: { current: 0 },
    selectedLinePlaybackPending: { current: false },
  };
}
