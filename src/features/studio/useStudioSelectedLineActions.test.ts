// @vitest-environment jsdom
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { selectedActionLineIds, useStudioSelectedLineActions } from "./useStudioSelectedLineActions";
import { baseModel, project } from "./useStudioSelectedLineActions.fixture";

const mocks = vi.hoisted(() => ({
  generateLine: vi.fn(),
  regenerateLine: vi.fn(),
  project: vi.fn(),
  cancelAutoRender: vi.fn(),
  deleteLines: vi.fn(),
  cleanupLineTakes: vi.fn(),
}));
vi.mock("../../api", () => ({ api: mocks }));
vi.mock("../script/scriptLineDeletionMotion", () => ({ beginScriptLineDeletion: () => ({ complete: vi.fn(), rollback: vi.fn() }) }));

beforeEach(() => {
  mocks.generateLine.mockReset().mockResolvedValue({});
  mocks.deleteLines.mockReset().mockResolvedValue({ ...project, revision: 1 });
  mocks.cleanupLineTakes.mockReset().mockResolvedValue({ ...project, revision: 1 });
  mocks.regenerateLine.mockReset().mockResolvedValue({});
  mocks.project.mockReset().mockResolvedValue(project);
  mocks.cancelAutoRender.mockReset().mockResolvedValue({ cancelled: true });
});

describe("selectedActionLineIds", () => {
  it("orders a sparse multi-selection by script line number", () => {
    expect(selectedActionLineIds(project, ["line-4", "line-1", "line-3"], "line-3")).toEqual(["line-1", "line-3", "line-4"]);
  });

  it("uses only a clicked line outside the current selection", () => {
    expect(selectedActionLineIds(project, ["line-1", "line-2"], "line-4")).toEqual(["line-4"]);
  });

  it("replaces generated rows, creates missing rows, then plays the mixed selection in script order", async () => {
    const runWithAutoRenderPriority = vi.fn(async (action: () => Promise<void>) => action());
    const playSelectedLines = vi.fn();
    const applyGeneratedTake = vi.fn();
    const model = {
      ...baseModel(),
      projectRef: { current: project },
      selectedLineIds: ["line-3", "line-1"],
      selectedLineIdsRef: { current: ["line-3", "line-1"] },
      busy: "line-2",
      busyRef: { current: "line-2" },
      stopRef: { current: vi.fn() },
      autoRenderInProgress: { current: true },
      runWithAutoRenderPriority,
      playSelectedLines,
      applyGeneratedTake,
      autoRenderPriorityActive: { current: false },
      continuousPlayback: false,
      playingLineId: null,
      deleteLine: vi.fn(),
      selectedLineGenerationRun: { current: 0 },
      selectedLineGenerationActive: false,
      setSelectedLineGenerationActive: vi.fn(),
      selectedLinePlaybackStopRun: { current: 0 },
      selectedLinePlaybackPending: { current: false },
    };
    const { result } = renderHook(() => useStudioSelectedLineActions(model));

    let finishMissing!: (take: object) => void;
    mocks.generateLine.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishMissing = resolve;
        }),
    );
    let operation!: Promise<void>;
    act(() => {
      operation = result.current.generateSelectedLines(true, "line-3", true);
    });

    await waitFor(() => expect(playSelectedLines).toHaveBeenCalledWith(["line-1"]));
    expect(applyGeneratedTake).toHaveBeenCalledWith("scene-1", "line-1", expect.anything(), true, expect.objectContaining({ projectId: project.id }));
    expect(playSelectedLines).not.toHaveBeenCalledWith(["line-3"]);
    await waitFor(() => expect(mocks.generateLine).toHaveBeenCalledWith("line-3", "fast", true, undefined, undefined, expect.any(String)));
    await act(async () => {
      finishMissing({});
      await operation;
    });

    expect(runWithAutoRenderPriority).toHaveBeenCalledOnce();
    expect(mocks.regenerateLine).toHaveBeenCalledWith("line-1", "fast", true, undefined, undefined, expect.any(String));
    expect(mocks.generateLine).toHaveBeenCalledWith("line-3", "fast", true, undefined, undefined, expect.any(String));
    expect(mocks.regenerateLine.mock.calls[0][5]).toBe(mocks.generateLine.mock.calls[0][5]);
    expect(playSelectedLines).toHaveBeenLastCalledWith(["line-3"]);
  });

  it("keeps generating but does not resume generated playback after playback is stopped", async () => {
    const playbackStopRun = { current: 0 };
    const playSelectedLines = vi.fn();
    const applyGeneratedTake = vi.fn();
    const model = {
      ...baseModel(),
      projectRef: { current: project },
      selectedLineIds: ["line-1", "line-3"],
      selectedLineIdsRef: { current: ["line-1", "line-3"] },
      busy: null,
      busyRef: { current: null },
      stopRef: { current: vi.fn() },
      autoRenderInProgress: { current: false },
      runWithAutoRenderPriority: async (action: () => Promise<void>) => action(),
      playSelectedLines,
      applyGeneratedTake,
      autoRenderPriorityActive: { current: false },
      continuousPlayback: false,
      playingLineId: null,
      deleteLine: vi.fn(),
      selectedLineGenerationRun: { current: 0 },
      selectedLineGenerationActive: false,
      setSelectedLineGenerationActive: vi.fn(),
      selectedLinePlaybackStopRun: playbackStopRun,
      selectedLinePlaybackPending: { current: false },
    };
    const { result } = renderHook(() => useStudioSelectedLineActions(model));
    let finishSecond!: (take: object) => void;
    mocks.generateLine.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishSecond = resolve;
        }),
    );

    let operation!: Promise<void>;
    act(() => {
      operation = result.current.generateSelectedLines(true, "line-3", true);
    });
    await waitFor(() => expect(playSelectedLines).toHaveBeenCalledWith(["line-1"]));
    playbackStopRun.current += 1;
    await waitFor(() => expect(mocks.generateLine).toHaveBeenCalledWith("line-3", "fast", true, undefined, undefined, expect.any(String)));
    await act(async () => {
      finishSecond({});
      await operation;
    });

    expect(mocks.generateLine).toHaveBeenCalledWith("line-3", "fast", true, undefined, undefined, expect.any(String));
    expect(playSelectedLines).toHaveBeenCalledTimes(1);
  });
});
