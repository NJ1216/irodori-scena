import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fixture from "../../../tests/fixtures/project-contract.json";
import { api } from "../../api";
import type { DraftJob, LlmConnection, StudioProject, TtsProjectSelection, TtsRegistry } from "../../types";
import { ModelCapabilitiesProvider } from "../shared/ModelCapabilitiesProvider";
import { modelRegistryCache } from "../shared/modelRegistryCache";
import type { ProjectEditSession } from "../studio/projectEditSession";
import { AiDirectionDialog } from "./AiDirectionDialog";

const selection: TtsProjectSelection = { engine: { repo: "e", commit: "c", externalId: null }, model: { repo: "m", revision: "r" }, codecRevision: "c", optimizationProfile: "compatible" };
const withControl = (expressionControl: "emoji" | "tags") => modelRegistryCache.setTts({ version: 1, defaultEngineId: null, defaultModelId: null, engines: [], models: [], libraries: [], projectSelection: selection, selectedModelCapabilities: { expressionControl } } as TtsRegistry);
const project = structuredClone(fixture) as unknown as StudioProject;
const castName = project.characters[0].name;
const connection = { model: "test-model" } as LlmConnection;
const session = { runServer: (action: (token: unknown) => Promise<unknown>) => action({}) } as unknown as ProjectEditSession;

function renderDialog(control: "emoji" | "tags") {
  withControl(control);
  return render(
    <ModelCapabilitiesProvider selection={selection}>
      <AiDirectionDialog project={project} projectSession={session} connection={connection} onClose={vi.fn()} onComplete={vi.fn()} onNotice={vi.fn()} />
    </ModelCapabilitiesProvider>,
  );
}

describe("AI direction on an emoji model (v4.1 regression)", () => {
  beforeEach(() => modelRegistryCache.reset());
  // A failed assertion skips the in-test mockRestore; a leftover spy would hand its calls to the next test.
  afterEach(() => vi.restoreAllMocks());

  it("keeps the labels, the 45-emoji allowlist and the payload keys", async () => {
    const user = userEvent.setup();
    const start = vi.spyOn(api, "startAiJob").mockResolvedValue({} as DraftJob);
    renderDialog("emoji");
    expect(screen.getByRole("button", { name: "表情EMOJI：追加。クリックで切り替え" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /音タグ|範囲タグ/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "キャストごとのタグ" })).not.toBeInTheDocument();
    expect(screen.getByText("許可する表情EMOJI")).toBeInTheDocument();
    expect(screen.getByText("45/45 個を許可")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "キャストごとの表情EMOJI" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "AI演出を反映" }));
    await waitFor(() => expect(start).toHaveBeenCalled());
    const payload = start.mock.calls[0][0] as Record<string, unknown>;
    expect(payload).toMatchObject({ emoji_expressions: true, remove_emoji_expressions: false, cast_settings: { character_contract: { emoji_expressions: true } } });
    expect(Object.keys(payload).filter((key) => /tag_|scope|sound/.test(key))).toEqual([]);
    start.mockRestore();
  });
});

describe("AI direction on a tags model", () => {
  beforeEach(() => modelRegistryCache.reset());
  afterEach(() => vi.restoreAllMocks());

  it("labels the mode toggle and the step-3 section with the tag wording, all casts on, without an allowlist", () => {
    renderDialog("tags");
    expect(screen.getByRole("button", { name: "表情タグ：追加。クリックで切り替え" })).toBeInTheDocument();
    expect(screen.queryByText("許可する表情EMOJI")).not.toBeInTheDocument();
    expect(screen.queryByText(/個を許可/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "全許可" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /キャストごとのタグ/ })).toBeInTheDocument();
    const group = screen.getByRole("group", { name: "キャストごとのタグ" });
    expect(group.querySelectorAll('input[type="checkbox"]:checked')).toHaveLength(group.querySelectorAll('input[type="checkbox"]').length);
    expect(group.querySelectorAll('input[type="checkbox"]').length).toBeGreaterThan(0);
  });

  it("sends tag_expressions per cast and does not block the run button on an empty emoji allowlist", async () => {
    const user = userEvent.setup();
    const start = vi.spyOn(api, "startAiJob").mockResolvedValue({} as DraftJob);
    renderDialog("tags");
    expect(screen.getByRole("button", { name: "AI演出を反映" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "AI演出を反映" }));
    await waitFor(() => expect(start).toHaveBeenCalled());
    const payload = start.mock.calls[0][0] as Record<string, unknown>;
    expect(payload).toMatchObject({ tag_expressions: true, remove_tag_expressions: false, emoji_expressions: false, remove_emoji_expressions: false, cast_settings: { character_contract: { tag_expressions: true } } });
    expect(payload).not.toHaveProperty("allowed_emojis");
    expect(JSON.stringify(payload.cast_settings)).not.toContain("emoji_expressions");
    start.mockRestore();
  });

  it("sends tag_expressions false for a cast the owner turned off", async () => {
    const user = userEvent.setup();
    const start = vi.spyOn(api, "startAiJob").mockResolvedValue({} as DraftJob);
    renderDialog("tags");
    await user.click(screen.getByRole("checkbox", { name: new RegExp(castName) }));
    await user.click(screen.getByRole("button", { name: "AI演出を反映" }));
    await waitFor(() => expect(start).toHaveBeenCalled());
    expect(start.mock.calls[0][0]).toMatchObject({ cast_settings: { character_contract: { tag_expressions: false } } });
    start.mockRestore();
  });

  it("lists the six items and sends only the added kinds, keeping a removed sibling as its own removal flag", async () => {
    const user = userEvent.setup();
    const start = vi.spyOn(api, "startAiJob").mockResolvedValue({} as DraftJob);
    renderDialog("tags");
    const labels = ["表情タグ", "音タグ", "範囲タグ", "ト書き", "話速", "発話間隔"];
    for (const label of labels) expect(screen.getByRole("button", { name: `${label}：追加。クリックで切り替え` })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "表情タグ：追加。クリックで切り替え" }));
    await user.click(screen.getByRole("button", { name: "表情タグ：削除。クリックで切り替え" }));
    await user.click(screen.getByRole("button", { name: "範囲タグ：追加。クリックで切り替え" }));
    await user.click(screen.getByRole("button", { name: "AI演出を反映" }));
    await waitFor(() => expect(start).toHaveBeenCalled());
    expect(start.mock.calls[0][0]).toMatchObject({ tag_expressions: false, sound_tags: true, scope_tags: false, remove_tag_expressions: false, remove_sound_tags: false, remove_scope_tags: true, cast_settings: { character_contract: { tag_expressions: true } } });
    start.mockRestore();
  });

  it("ignores a 削除 left on a tag kind once the model changes to an emoji model", async () => {
    const user = userEvent.setup();
    renderDialog("tags");
    const press = (label: string, state: string) => user.click(screen.getByRole("button", { name: `${label}：${state}。クリックで切り替え` }));
    await press("音タグ", "追加");
    for (const label of ["表情タグ", "範囲タグ", "ト書き", "話速", "発話間隔"]) {
      await press(label, "追加");
      await press(label, "削除");
    }
    expect(screen.getByRole("button", { name: "AI演出を反映" })).toBeEnabled();
    act(() => withControl("emoji"));
    expect(screen.getByRole("button", { name: "AI演出を反映" })).toBeDisabled();
  });

  it("sends tag_expressions false for every cast left off and remove_tag_expressions when the toggle is set to delete", async () => {
    const user = userEvent.setup();
    const start = vi.spyOn(api, "startAiJob").mockResolvedValue({} as DraftJob);
    renderDialog("tags");
    await user.click(screen.getByRole("button", { name: "表情タグ：追加。クリックで切り替え" }));
    expect(screen.getByRole("group", { name: "キャストごとのタグ" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "音タグ：追加。クリックで切り替え" }));
    await user.click(screen.getByRole("button", { name: "範囲タグ：追加。クリックで切り替え" }));
    expect(screen.queryByRole("group", { name: "キャストごとのタグ" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "AI演出を反映" }));
    await waitFor(() => expect(start).toHaveBeenCalled());
    expect(start.mock.calls[0][0]).toMatchObject({ tag_expressions: false, sound_tags: false, scope_tags: false, remove_tag_expressions: true, remove_sound_tags: true, remove_scope_tags: true });
    start.mockRestore();
  });

  it("switches sets when the model changes while the dialog is open and keeps the other inputs", async () => {
    const user = userEvent.setup();
    renderDialog("emoji");
    await user.click(screen.getByRole("checkbox", { name: "既存の設定を上書きする" }));
    act(() => withControl("tags"));
    expect(screen.getByRole("group", { name: "キャストごとのタグ" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "既存の設定を上書きする" })).toBeChecked();
    act(() => withControl("emoji"));
    expect(screen.getByText("45/45 個を許可")).toBeInTheDocument();
    act(() => withControl("tags"));
    const start = vi.spyOn(api, "startAiJob").mockResolvedValue({} as DraftJob);
    await user.click(screen.getByRole("button", { name: "AI演出を反映" }));
    await waitFor(() => expect(start).toHaveBeenCalled());
    const payload = start.mock.calls[0][0] as Record<string, unknown>;
    expect(payload).toMatchObject({ emoji_expressions: false, tag_expressions: true });
    expect(payload).not.toHaveProperty("allowed_emojis");
    start.mockRestore();
  });
});
