import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { PronunciationDictionaryChangeResult, PronunciationDictionaryEntry } from "../../types";
import { discardDictionaryRun } from "./dictionarySuggestionRun";
import { clearCachedDictionaryEntries } from "./usePronunciationDictionary";
import { PronunciationDictionaryView } from "./PronunciationDictionaryView";

vi.mock("../../api", () => ({
  HISTORY_APPLIED_EVENT: "test-history-applied",
  api: { pronunciationDictionary: vi.fn(), changePronunciationDictionary: vi.fn() },
}));

const entry = (reading: string): PronunciationDictionaryEntry => ({ id: "m1", term: "Tokyo", reading, source: "manual", sourceKeys: ["manual"], suggestedReading: reading, userEdited: false, locked: false, scopes: ["global"], globalId: "m1", projectId: null });

describe("読みを推測 across page visits", () => {
  let finish: (result: PronunciationDictionaryChangeResult) => void;
  beforeEach(() => {
    localStorage.setItem("pronunciation-suggest-readings", "true");
    vi.mocked(api.pronunciationDictionary).mockResolvedValue([entry("")]);
    vi.mocked(api.changePronunciationDictionary).mockImplementation(() => new Promise((resolve) => (finish = resolve)));
  });
  afterEach(() => {
    act(() => discardDictionaryRun());
    vi.clearAllMocks();
  });

  async function startRun(onNotice = vi.fn()) {
    const first = render(<PronunciationDictionaryView characters={[]} onNotice={onNotice} onRegenerate={vi.fn()} />);
    const start = await screen.findByRole("button", { name: "読みを推測" });
    act(() => start.click());
    await screen.findByRole("button", { name: /読みを推測: 考え中/ });
    return { first, onNotice };
  }

  it("keeps the lock and running state when the page is left and opened again, then shows the landed reading", async () => {
    const { first, onNotice } = await startRun();
    first.unmount();
    render(<PronunciationDictionaryView characters={[]} onNotice={onNotice} onRegenerate={vi.fn()} />);

    const running = await screen.findByRole("button", { name: /読みを推測: 考え中/ });
    expect(running).toHaveAttribute("aria-busy", "true");
    expect(await screen.findByRole("button", { name: "Tokyo" })).toBeInTheDocument();
    expect(vi.mocked(api.changePronunciationDictionary)).toHaveBeenCalledTimes(1);

    await act(async () => finish({ entries: [entry("とうきょう")], affectedLineIds: [] }));
    await waitFor(() => expect(screen.getByText("とうきょう")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "読みを推測" })).toBeEnabled();
    expect(onNotice).toHaveBeenCalledWith("1件の読みを推測しました。");
  });

  it("lands the reading in the cache when the run ends while the page is closed", async () => {
    const { first, onNotice } = await startRun();
    first.unmount();
    await act(async () => finish({ entries: [entry("とうきょう")], affectedLineIds: [] }));
    vi.mocked(api.pronunciationDictionary).mockResolvedValue([entry("とうきょう")]);
    render(<PronunciationDictionaryView characters={[]} onNotice={onNotice} onRegenerate={vi.fn()} />);
    expect(await screen.findByText("とうきょう")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "読みを推測" })).toBeEnabled();
  });

  it("applies and announces nothing when the project is replaced during the run", async () => {
    const { onNotice } = await startRun();
    act(() => discardDictionaryRun());
    expect(screen.getByRole("button", { name: "読みを推測" })).toBeEnabled();
    await act(async () => finish({ entries: [entry("とうきょう")], affectedLineIds: [] }));
    expect(onNotice).not.toHaveBeenCalled();
    expect(screen.queryByText("とうきょう")).not.toBeInTheDocument();
  });

  it("keeps the regeneration offer of a run that ended off-page for the page opened next", async () => {
    const { first, onNotice } = await startRun();
    first.unmount();
    await act(async () => finish({ entries: [entry("とうきょう")], affectedLineIds: ["line-1", "line-2"] }));
    vi.mocked(api.pronunciationDictionary).mockResolvedValue([entry("とうきょう")]);
    render(<PronunciationDictionaryView characters={[]} onNotice={onNotice} onRegenerate={vi.fn()} />);
    expect(await screen.findByRole("dialog")).toHaveTextContent("2行の読みが変わります");
  });

  it("reloads a mounted page instead of showing the old project's entries after a project change", async () => {
    vi.mocked(api.pronunciationDictionary).mockResolvedValueOnce([entry("")]);
    render(<PronunciationDictionaryView characters={[]} onNotice={vi.fn()} onRegenerate={vi.fn()} />);
    await screen.findByRole("button", { name: "Tokyo" });
    vi.mocked(api.pronunciationDictionary).mockResolvedValue([{ ...entry(""), id: "m2", term: "Osaka", globalId: "m2" }]);
    act(() => {
      discardDictionaryRun();
      clearCachedDictionaryEntries();
    });
    expect(await screen.findByRole("button", { name: "Osaka" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tokyo" })).not.toBeInTheDocument();
  });

  it("offers only the lines that still exist, and no offer when none remain", async () => {
    const run = async (exists: (id: string) => boolean) => {
      const { first, onNotice } = await startRun();
      first.unmount();
      await act(async () => finish({ entries: [entry("とうきょう")], affectedLineIds: ["line-1", "line-2"] }));
      vi.mocked(api.pronunciationDictionary).mockResolvedValue([entry("とうきょう")]);
      return render(<PronunciationDictionaryView characters={[]} onNotice={onNotice} onRegenerate={vi.fn()} lineExists={exists} />);
    };
    const partial = await run((id) => id === "line-2");
    expect(await screen.findByRole("dialog")).toHaveTextContent("1行の読みが変わります");
    partial.unmount();
    act(() => discardDictionaryRun());
    await run(() => false);
    await screen.findByText("とうきょう");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
