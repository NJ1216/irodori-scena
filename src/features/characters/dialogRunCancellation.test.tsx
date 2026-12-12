import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Character, StudioProject } from "../../types";
import { useCharacterImagePromptSuggestion } from "./useCharacterImagePromptSuggestion";
import { useCharacterProfileSuggestion } from "./useCharacterProfileSuggestion";
import { useCharacterVoiceDesignController } from "./useCharacterVoiceDesignController";

const mocks = vi.hoisted(() => ({
  suggestImagePrompt: vi.fn(),
  suggestVoiceDesign: vi.fn(),
  startProfile: vi.fn(),
  profileEvents: vi.fn(),
  profileJob: vi.fn(),
  cancelProfile: vi.fn(),
}));
vi.mock("../../api", () => ({
  api: {
    suggestCharacterImagePrompt: mocks.suggestImagePrompt,
    suggestVoiceDesign: mocks.suggestVoiceDesign,
    startCharacterProfileSuggestion: mocks.startProfile,
    characterProfileSuggestionEvents: mocks.profileEvents,
    characterProfileSuggestionJob: mocks.profileJob,
    cancelCharacterProfileSuggestion: mocks.cancelProfile,
  },
}));

const editing = { id: "cast-1", name: "彩" } as Character;
const submit = { preventDefault: vi.fn() } as never;

/** A request that stays pending until its signal aborts, like a cancelled fetch. */
function pendingUntilAborted() {
  const seen: { signal?: AbortSignal } = {};
  const implementation = (_payload: unknown, signal?: AbortSignal) => {
    seen.signal = signal;
    return new Promise((_resolve, reject) => signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
  };
  return { seen, implementation };
}

beforeEach(() => vi.clearAllMocks());
afterEach(() => vi.restoreAllMocks());

describe("image prompt dialog run", () => {
  function setup(onPromptReady = vi.fn().mockResolvedValue(true)) {
    const onBusy = vi.fn();
    const hook = renderHook(() => useCharacterImagePromptSuggestion({ connection: {} as never, busy: null, onBusy, editing, name: "彩", profile: "", profileDetails: () => ({}) as never, onPromptReady }));
    return { ...hook, onBusy, onPromptReady };
  }

  it("is cancelled by closing the dialog and then saves nothing and shows no error", async () => {
    const pending = pendingUntilAborted();
    mocks.suggestImagePrompt.mockImplementation(pending.implementation);
    const hook = setup();
    act(() => hook.result.current.setImagePromptSuggestionOpen(true));
    let run!: Promise<void>;
    act(() => {
      run = hook.result.current.suggestCharacterImagePrompt(submit);
    });
    expect(pending.seen.signal?.aborted).toBe(false);

    act(() => hook.result.current.setImagePromptSuggestionOpen(false));
    await act(() => run);

    expect(pending.seen.signal?.aborted).toBe(true);
    expect(hook.onPromptReady).not.toHaveBeenCalled();
    expect(hook.result.current.imagePromptSuggestionError).toBe("");
    expect(hook.onBusy).toHaveBeenLastCalledWith(null);
  });

  it("is cancelled when its page unmounts and never saves the character from a stale snapshot", async () => {
    const pending = pendingUntilAborted();
    mocks.suggestImagePrompt.mockImplementation(pending.implementation);
    const hook = setup();
    act(() => hook.result.current.setImagePromptSuggestionOpen(true));
    let run!: Promise<void>;
    act(() => {
      run = hook.result.current.suggestCharacterImagePrompt(submit);
    });
    hook.unmount();
    await run;
    expect(pending.seen.signal?.aborted).toBe(true);
    expect(hook.onPromptReady).not.toHaveBeenCalled();
    expect(hook.onBusy).toHaveBeenLastCalledWith(null);
  });

  it("is cancelled when the cast being edited goes away", async () => {
    const pending = pendingUntilAborted();
    mocks.suggestImagePrompt.mockImplementation(pending.implementation);
    let current: Character | null = editing;
    const onBusy = vi.fn();
    const onPromptReady = vi.fn().mockResolvedValue(true);
    const hook = renderHook(() => useCharacterImagePromptSuggestion({ connection: {} as never, busy: null, onBusy, editing: current, name: "", profile: "", profileDetails: () => ({}) as never, onPromptReady }));
    act(() => hook.result.current.setImagePromptSuggestionOpen(true));
    act(() => void hook.result.current.suggestCharacterImagePrompt(submit));
    current = null;
    hook.rerender();
    expect(pending.seen.signal?.aborted).toBe(true);
  });
});

describe("voice design suggestion dialog run", () => {
  const project = { settings: { speechRate: 1, textCfg: 3, voiceCfg: 3 }, candidates: [], characters: [] } as unknown as StudioProject;
  function setup() {
    const params = { project, connection: { model: "m" } as never, busy: null, onGenerateCandidates: vi.fn(), onSaveVoiceDesign: vi.fn(), onImportVoiceDesignReference: vi.fn(), onClearCandidates: vi.fn(), onNotice: vi.fn(), onStatusNotice: vi.fn(), onBusy: vi.fn() };
    const hook = renderHook(() => useCharacterVoiceDesignController(params));
    act(() => {
      hook.result.current.setSourceKeywords("穏やかな女性");
      hook.result.current.setVoiceSuggestionOpen(true);
    });
    return { ...hook, params };
  }

  it("is cancelled by closing the dialog and applies nothing, with no notice", async () => {
    const pending = pendingUntilAborted();
    mocks.suggestVoiceDesign.mockImplementation(pending.implementation);
    const hook = setup();
    let run!: Promise<void>;
    act(() => {
      run = hook.result.current.suggestVoiceDesign(submit);
    });
    expect(pending.seen.signal?.aborted).toBe(false);
    act(() => hook.result.current.setVoiceSuggestionOpen(false));
    await act(() => run);
    expect(pending.seen.signal?.aborted).toBe(true);
    expect(hook.params.onStatusNotice).not.toHaveBeenCalled();
    expect(hook.params.onNotice).not.toHaveBeenCalled();
    expect(hook.params.onBusy).toHaveBeenLastCalledWith(null);
  });

  it("is cancelled when the page unmounts", async () => {
    const pending = pendingUntilAborted();
    mocks.suggestVoiceDesign.mockImplementation(pending.implementation);
    const hook = setup();
    let run!: Promise<void>;
    act(() => {
      run = hook.result.current.suggestVoiceDesign(submit);
    });
    hook.unmount();
    await run;
    expect(pending.seen.signal?.aborted).toBe(true);
    expect(hook.params.onNotice).not.toHaveBeenCalled();
    expect(hook.params.onStatusNotice).not.toHaveBeenCalled();
  });
});

describe("cast profile suggestion dialog run", () => {
  const project = { characters: [editing] } as unknown as StudioProject;
  function setup(editingCast: Character | null = editing) {
    const onBusy = vi.fn();
    const params = {
      project,
      connection: { model: "m" } as never,
      busy: "character-profile-suggestion" as string | null,
      editing: editingCast,
      editName: "彩",
      editProfile: "",
      details: () => ({}) as never,
      setEditName: vi.fn(),
      setEditDetails: vi.fn(),
      setEditAliases: vi.fn(),
      setEditFirstPerson: vi.fn(),
      setEditSecondPerson: vi.fn(),
      onNotice: vi.fn(),
      onStatusNotice: vi.fn(),
      onBusy,
    };
    mocks.startProfile.mockResolvedValue({ id: "job-1", message: "開始" });
    mocks.cancelProfile.mockResolvedValue({});
    mocks.profileEvents.mockImplementation((_id: string, _on: unknown, options?: { signal?: AbortSignal }) => new Promise((_resolve, reject) => options?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))));
    const hook = renderHook((props: typeof params) => useCharacterProfileSuggestion(props), { initialProps: params });
    return { ...hook, params, onBusy };
  }
  const started = async (hook: ReturnType<typeof setup>) => {
    await act(async () => void hook.result.current.suggestCharacterProfile(submit));
    await vi.waitFor(() => expect(mocks.profileEvents).toHaveBeenCalled());
  };

  it("cancels the server job and releases the busy lock when the page unmounts", async () => {
    const hook = setup();
    await started(hook);
    hook.unmount();
    await vi.waitFor(() => expect(mocks.cancelProfile).toHaveBeenCalledWith("job-1"));
    expect(hook.onBusy).toHaveBeenLastCalledWith(null);
    expect(hook.params.setEditDetails).not.toHaveBeenCalled();
    expect(hook.params.onNotice).not.toHaveBeenCalled();
  });

  it("cancels the server job when the cast being edited goes away", async () => {
    const hook = setup();
    await started(hook);
    hook.rerender({ ...hook.params, editing: null });
    await vi.waitFor(() => expect(mocks.cancelProfile).toHaveBeenCalledWith("job-1"));
    expect(hook.onBusy).toHaveBeenLastCalledWith(null);
  });

  it("applies nothing when cancelled even if the job result had already been fetched", async () => {
    const hook = setup();
    mocks.profileEvents.mockResolvedValue(undefined);
    mocks.profileJob.mockImplementation(async () => {
      await hook.result.current.cancelCharacterProfileSuggestion();
      return { status: "completed", result: { profileDetails: { aliases: ["あや"] }, incompleteFields: [] } };
    });
    await act(async () => void hook.result.current.suggestCharacterProfile(submit));
    await vi.waitFor(() => expect(mocks.cancelProfile).toHaveBeenCalled());
    expect(hook.params.setEditDetails).not.toHaveBeenCalled();
    expect(hook.onBusy).toHaveBeenLastCalledWith(null);
  });
});
