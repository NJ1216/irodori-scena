// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { StudioProject } from "../../types";
import { ProjectEditSession } from "../studio/projectEditSession";
import { LineAssistantDialog } from "./LineAssistantDialog";

const mocks = vi.hoisted(() => ({
  saveProject: vi.fn(),
  startScriptAssistantJob: vi.fn(),
  scriptAssistantJob: vi.fn(),
  cancelScriptAssistantJob: vi.fn(),
  suggestScriptAssistant: vi.fn(),
}));
vi.mock("../../api", () => ({
  api: {
    saveProject: mocks.saveProject,
    startScriptAssistantJob: mocks.startScriptAssistantJob,
    scriptAssistantJob: mocks.scriptAssistantJob,
    cancelScriptAssistantJob: mocks.cancelScriptAssistantJob,
    suggestScriptAssistant: mocks.suggestScriptAssistant,
    applyScriptAssistantProposal: vi.fn(),
  },
}));

const character = (id: string, name: string) => ({
  id,
  name,
  profile: "",
  voiceKeywords: "",
  referenceAudioUrl: "",
  referenceFile: "",
  createdAt: 1,
});
const project = {
  version: 1,
  revision: 0,
  id: "project",
  title: "台本",
  candidates: [],
  characters: [character("a", "彩"), character("b", "蓮"), character("c", "凪")],
  scenes: [
    {
      id: "scene",
      title: "駅前",
      lines: [
        { id: "one", characterId: "a", text: "一行目", stageDirection: "", takes: [], selectedTakeId: null },
        { id: "two", characterId: "b", text: "二行目", stageDirection: "", takes: [], selectedTakeId: null },
      ],
    },
  ],
  settings: {
    speechRate: 1,
    steps: 16,
    textCfg: 1.5,
    voiceCfg: 2,
    seed: 1,
    quality: "fast",
    llmBaseUrl: "",
    llmModel: "",
  },
} satisfies StudioProject;

const connection = { provider: "ollama" as const, baseUrl: "", model: "model", apiKeyEnabled: false, hasApiKey: false, apiKey: "", engineDir: "", engineDirVerified: false };
function projectSession() {
  const session = new ProjectEditSession(() => {});
  session.replace(project);
  session.persistence = {
    save: async (value) => {
      await mocks.saveProject(value);
      return true;
    },
    wait: async () => true,
    pause: () => {},
    resume: () => {},
    rebasePending: () => {},
  };
  return session;
}

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  mocks.saveProject.mockReset().mockResolvedValue(project);
  mocks.startScriptAssistantJob.mockReset().mockResolvedValue({ id: "job", operation: "paraphrase", status: "generating", phase: "dialogue", message: "生成中", overallProgress: 10 });
  mocks.scriptAssistantJob.mockReset().mockImplementation(() => new Promise(() => undefined));
  mocks.cancelScriptAssistantJob.mockReset().mockResolvedValue({});
  mocks.suggestScriptAssistant.mockReset();
});

const callbacks = () => ({ onBusy: vi.fn(), onClose: vi.fn(), onGenerated: vi.fn(), onNotice: vi.fn() });

function setup() {
  const handlers = callbacks();
  const session = projectSession();
  const ui = (busy: string | null) => <LineAssistantDialog projectSession={session} project={project} connection={connection} connectionReady target={{ kind: "rewrite", lineIds: ["one"] }} busy={busy} {...handlers} />;
  const view = render(ui(null));
  return { ...view, ...handlers, ui };
}

async function startRun() {
  const view = setup();
  await userEvent.click(screen.getByRole("button", { name: /提案を生成/ }));
  await waitFor(() => expect(mocks.startScriptAssistantJob).toHaveBeenCalled());
  await screen.findByText("生成中");
  // The studio holds the busy lock for the whole run.
  view.rerender(view.ui("script-assistant-generate"));
  return view;
}

describe("LineAssistantDialog dismissal while generating", () => {
  it("cancels the job and closes on Escape", async () => {
    const view = await startRun();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(view.onClose).toHaveBeenCalled());
    expect(mocks.cancelScriptAssistantJob).toHaveBeenCalledWith("job");
    expect(view.onBusy).toHaveBeenLastCalledWith(null);
    expect(view.onNotice).not.toHaveBeenCalled();
  });

  it("cancels the job and closes on a backdrop press", async () => {
    const view = await startRun();
    const backdrop = document.querySelector(".modal-backdrop") as HTMLElement;
    await userEvent.pointer({ keys: "[MouseLeft]", target: backdrop });
    await waitFor(() => expect(view.onClose).toHaveBeenCalled());
    expect(mocks.cancelScriptAssistantJob).toHaveBeenCalledWith("job");
  });

  it("cancels the job and releases the busy lock when the dialog unmounts", async () => {
    const view = await startRun();
    view.unmount();
    await waitFor(() => expect(mocks.cancelScriptAssistantJob).toHaveBeenCalledWith("job"));
    expect(view.onBusy).toHaveBeenLastCalledWith(null);
    expect(view.onNotice).not.toHaveBeenCalled();
  });

  it("does not cancel a finished job when it unmounts", async () => {
    mocks.startScriptAssistantJob.mockResolvedValue({ id: "job", operation: "paraphrase", status: "completed", phase: "completed", message: "完了", overallProgress: 100, groups: [] });
    const view = setup();
    await userEvent.click(screen.getByRole("button", { name: /提案を生成/ }));
    await waitFor(() => expect(mocks.startScriptAssistantJob).toHaveBeenCalled());
    view.unmount();
    expect(mocks.cancelScriptAssistantJob).not.toHaveBeenCalled();
  });
});
