import { act, render, renderHook, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../../tests/fixtures/project-contract.json";
import type { DraftJob, StudioProject } from "../../types";
import { ProjectEditSession } from "../studio/projectEditSession";
import { AiDirectionProgressDialog } from "./AiDirectionProgressDialog";
import { useAiDirectionForm } from "./useAiDirectionForm";

const api = vi.hoisted(() => ({ aiJob: vi.fn(), project: vi.fn(), startAiJob: vi.fn(), cancelAiJob: vi.fn() }));
vi.mock("../../api", () => ({ api }));

const job = (status: string) => ({ id: "direction", status, phase: "direction", message: "演出中", performanceCompletedLines: 0, performanceTotalLines: 2, overallProgress: 0 }) as unknown as DraftJob;

beforeEach(() => {
  vi.resetAllMocks();
  api.cancelAiJob.mockResolvedValue(job("cancelled"));
  api.aiJob.mockImplementation(() => new Promise(() => undefined));
});

function setup() {
  const session = new ProjectEditSession(vi.fn());
  const project = structuredClone(fixture) as StudioProject;
  session.replace(project);
  const callbacks = { onClose: vi.fn(), onComplete: vi.fn(), onNotice: vi.fn() };
  const hook = renderHook(() => useAiDirectionForm({ project, projectSession: session, ...callbacks }));
  return { ...hook, ...callbacks, session, project };
}

describe("AI direction run belongs to its dialog", () => {
  it("dismissing while the job runs cancels it on the server and closes", () => {
    const hook = setup();
    act(() => hook.result.current.setJob(job("generating")));
    act(() => hook.result.current.dismiss());
    expect(api.cancelAiJob).toHaveBeenCalledWith("direction");
    expect(hook.onClose).toHaveBeenCalledOnce();
    expect(hook.onNotice).not.toHaveBeenCalled();
  });

  it("unmounting while the job runs cancels it on the server", async () => {
    const hook = setup();
    act(() => hook.result.current.setJob(job("generating")));
    hook.unmount();
    await waitFor(() => expect(api.cancelAiJob).toHaveBeenCalledWith("direction"));
    expect(hook.onNotice).not.toHaveBeenCalled();
  });

  it.each(["completed", "failed", "cancelled"])("does not cancel a %s job when the dialog goes away", (status) => {
    const hook = setup();
    act(() => hook.result.current.setJob(job(status)));
    act(() => hook.result.current.dismiss());
    hook.unmount();
    expect(api.cancelAiJob).not.toHaveBeenCalled();
  });

  it("dismissing before any job exists only closes", () => {
    const hook = setup();
    act(() => hook.result.current.dismiss());
    hook.unmount();
    expect(hook.onClose).toHaveBeenCalledOnce();
    expect(api.cancelAiJob).not.toHaveBeenCalled();
  });

  it("stops a job that started after the dialog had already been left", async () => {
    let resolveStart!: (value: DraftJob) => void;
    api.startAiJob.mockImplementation(() => new Promise((done) => (resolveStart = done)));
    const hook = setup();
    let run!: Promise<void>;
    act(() => {
      run = hook.result.current.execute();
    });
    await waitFor(() => expect(api.startAiJob).toHaveBeenCalled());
    hook.unmount();
    await act(async () => {
      resolveStart(job("generating"));
      await run;
    });
    await waitFor(() => expect(api.cancelAiJob).toHaveBeenCalledWith("direction"));
  });
});

describe("AI direction dismissal keeps the project in step with the server", () => {
  const fresh = { ...(structuredClone(fixture) as StudioProject), title: "server copy" } as StudioProject;
  async function startedRun() {
    api.startAiJob.mockResolvedValue(job("generating"));
    api.project.mockResolvedValue(fresh);
    const hook = setup();
    await act(() => hook.result.current.execute());
    return hook;
  }

  it("reloads the project when the job had already committed and refuses the cancel", async () => {
    const hook = await startedRun();
    api.cancelAiJob.mockRejectedValue(new Error("409 no longer running"));
    act(() => hook.result.current.dismiss());
    await waitFor(() => expect(hook.onComplete).toHaveBeenCalledWith(fresh, [], "none", expect.anything()));
  });

  it("reloads even when the dialog was unmounted before the refusal arrived", async () => {
    const hook = await startedRun();
    api.cancelAiJob.mockRejectedValue(new Error("409 no longer running"));
    hook.unmount();
    await waitFor(() => expect(hook.onComplete).toHaveBeenCalledWith(fresh, [], "none", expect.anything()));
  });

  it("reloads when the cancel stopped a job that had already applied lines", async () => {
    const hook = await startedRun();
    api.cancelAiJob.mockResolvedValue({ ...job("cancelled"), performanceCompletedLines: 3 });
    act(() => hook.result.current.dismiss());
    await waitFor(() => expect(hook.onComplete).toHaveBeenCalledWith(fresh, [], "none", expect.anything()));
  });

  it("still reloads after an undo/redo bumped the generation in the same project, merging against the start base", async () => {
    const hook = await startedRun();
    act(() => void hook.session.restore(hook.session.capture(), hook.project));
    api.cancelAiJob.mockRejectedValue(new Error("409 no longer running"));
    act(() => hook.result.current.dismiss());
    await waitFor(() => expect(hook.onComplete).toHaveBeenCalled());
    const operation = hook.onComplete.mock.calls[0][3];
    expect(hook.session.isCurrent(operation)).toBe(true);
    expect(operation.base).toBe(hook.project);
  });

  it("never reloads after the project was switched", async () => {
    const hook = await startedRun();
    api.cancelAiJob.mockRejectedValue(new Error("409 no longer running"));
    act(() => hook.session.replace({ ...hook.project, id: "other" } as StudioProject));
    act(() => hook.result.current.dismiss());
    await waitFor(() => expect(api.cancelAiJob).toHaveBeenCalled());
    expect(api.project).not.toHaveBeenCalled();
    expect(hook.onComplete).not.toHaveBeenCalled();
  });

  it("does not reload after a clean cancel that applied nothing", async () => {
    const hook = await startedRun();
    act(() => hook.result.current.dismiss());
    await waitFor(() => expect(api.cancelAiJob).toHaveBeenCalled());
    expect(api.project).not.toHaveBeenCalled();
  });
});

describe("AI direction progress dialog dismissal", () => {
  it("leaves Escape and the backdrop to the 閉じる button once the job has finished, so close fires once", async () => {
    const onClose = vi.fn();
    render(<AiDirectionProgressDialog job={job("completed")} running={false} setJob={vi.fn()} onClose={onClose} />);
    await userEvent.keyboard("{Escape}");
    await userEvent.pointer({ keys: "[MouseLeft]", target: document.querySelector(".modal-backdrop") as HTMLElement });
    expect(onClose).not.toHaveBeenCalled();
  });

  it("Escape and a backdrop press call the dismissal while running", async () => {
    const onClose = vi.fn();
    render(<AiDirectionProgressDialog job={job("generating")} running setJob={vi.fn()} onClose={onClose} />);
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
    await userEvent.pointer({ keys: "[MouseLeft]", target: document.querySelector(".modal-backdrop") as HTMLElement });
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
