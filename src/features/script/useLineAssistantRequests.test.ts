import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useLineAssistantRequests } from "./useLineAssistantRequests";

const mocks = vi.hoisted(() => ({ suggestScriptAssistant: vi.fn() }));
vi.mock("../../api", () => ({ api: { suggestScriptAssistant: mocks.suggestScriptAssistant } }));

function model(save: () => Promise<boolean>) {
  const queue: Array<() => void> = [];
  const runServer = vi.fn(<T>(action: () => Promise<T>) => new Promise<T>((resolve, reject) => queue.push(() => void action().then(resolve, reject))));
  return {
    queue,
    runServer,
    value: {
      projectSession: { save, runServer, requestProject: vi.fn() },
      validate: () => true,
      payload: () => ({ scene_id: "scene" }) as never,
      instruction: "もっと明るく",
      setInstruction: vi.fn(),
      job: null,
      setJob: vi.fn(),
      acceptedRows: new Set<string>(),
      acceptedGroups: new Set<string>(),
      onBusy: vi.fn(),
      onNotice: vi.fn(),
      onGenerated: vi.fn(),
    },
  };
}

describe("useLineAssistantRequests refine cancel", () => {
  it("returns to idle at once when cancelled during the save, and never sends the request", async () => {
    let finishSave: (saved: boolean) => void = () => {};
    const m = model(() => new Promise<boolean>((resolve) => (finishSave = resolve)));
    const { result } = renderHook(() => useLineAssistantRequests(m.value as never));
    let done: Promise<void> = Promise.resolve();
    act(() => void (done = result.current.refine()));
    expect(result.current.refineRun.key).toBe("refine");
    await act(async () => result.current.refineRun.onCancel());
    await act(async () => done);
    expect(result.current.refineRun.key).toBeNull();
    expect(m.value.onBusy).toHaveBeenLastCalledWith(null);
    await act(async () => finishSave(true));
    expect(m.runServer).not.toHaveBeenCalled();
    expect(mocks.suggestScriptAssistant).not.toHaveBeenCalled();
    expect(m.value.setInstruction).not.toHaveBeenCalled();
    expect(m.value.onNotice).not.toHaveBeenCalled();
  });

  it("does not start the request when cancelled while it waits in the project queue", async () => {
    const m = model(() => Promise.resolve(true));
    const { result } = renderHook(() => useLineAssistantRequests(m.value as never));
    let done: Promise<void> = Promise.resolve();
    act(() => void (done = result.current.refine()));
    await vi.waitFor(() => expect(m.queue).toHaveLength(1));
    await act(async () => result.current.refineRun.onCancel());
    await act(async () => done);
    expect(result.current.refineRun.key).toBeNull();
    await act(async () => m.queue[0]());
    expect(mocks.suggestScriptAssistant).not.toHaveBeenCalled();
    expect(m.value.onNotice).not.toHaveBeenCalled();
  });
});
