import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { LlmConnection, StudioProject } from "../../types";
import { ProjectEditSession } from "../studio/projectEditSession";
import type { DraftComposerState } from "../studio/types";
import { IRODORI_EMOJI_PALETTE } from "../shared/studio-utils";
import { DraftView } from "./DraftView";
import { useDraftThemeRun } from "./useDraftThemeRun";

vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    disconnect() {}
  },
);

const project = { id: "p1", settings: { speechRate: 1.2, lineGap: 0.7 }, characters: [{ id: "cast-a", name: "あかり" }] } as unknown as StudioProject;
const connection = { provider: "ollama", baseUrl: "http://127.0.0.1:11434/v1", model: "test-model", apiKeyEnabled: false, hasApiKey: false, apiKey: "" } as LlmConnection;
const initial: DraftComposerState = {
  simultaneousCues: true,
  overlappingSpeech: true,
  selectedIds: ["cast-a"],
  minutes: 3,
  theme: "元のテーマ",
  apiKey: "",
  provider: "ollama",
  baseUrl: connection.baseUrl,
  model: connection.model,
  castSettings: {},
  performance: { speechRateMin: 0.85, speechRateMax: 1.35, gapMin: 0, gapMax: 5, allowedEmojis: IRODORI_EMOJI_PALETTE.map(([emoji]) => emoji) },
};

/** The studio owns the run and the composer; the page is only mounted while its tab is open. */
function Studio({ session, onNotice }: { session: ProjectEditSession; onNotice: (text: string) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [composer, setComposer] = useState(initial);
  const [page, setPage] = useState(true);
  const themeRun = useDraftThemeRun({ editSession: session, onComposerChange: setComposer, onNotice, onBusy: setBusy });
  return (
    <>
      <button onClick={() => setPage((value) => !value)}>tab</button>
      {page && <DraftView project={project} connection={connection} job={null} busy={busy} composer={composer} onComposerChange={setComposer} onStartJob={vi.fn()} onCancelJob={vi.fn(async () => {})} onNotice={onNotice} themeRun={themeRun} />}
      <button onClick={() => setBusy("character-profile-suggestion")}>other</button>
      <button onClick={() => setBusy(null)}>release</button>
      <output data-testid="busy">{busy}</output>
      <output data-testid="theme">{composer.theme}</output>
    </>
  );
}

afterEach(() => vi.restoreAllMocks());

describe("draft theme run across tabs", () => {
  it("keeps running while the page is unmounted and lands in the composer the user left", async () => {
    const user = userEvent.setup();
    let resolve: (value: { theme: string }) => void = () => {};
    let signal: AbortSignal | undefined;
    vi.spyOn(api, "suggestTheme").mockImplementation((_payload, given) => {
      signal = given;
      return new Promise((done) => (resolve = done));
    });
    render(<Studio session={new ProjectEditSession(() => {})} onNotice={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /アイディアを広げる/ }));
    await screen.findByRole("button", { name: /アイディアを広げる: 考え中/ });

    await user.click(screen.getByRole("button", { name: "tab" }));
    expect(screen.queryByRole("textbox", { name: "テーマ／状況" })).not.toBeInTheDocument();
    expect(signal?.aborted).toBe(false);

    await user.click(screen.getByRole("button", { name: "tab" }));
    const field = screen.getByRole("textbox", { name: "テーマ／状況" });
    expect(field).toHaveAttribute("readonly");
    expect(field.parentElement).toHaveClass("is-ai-busy");
    expect(screen.getByRole("button", { name: /アイディアを広げる: 考え中/ })).toBeInTheDocument();

    await act(async () => resolve({ theme: "広げたテーマ" }));
    await waitFor(() => expect(field).toHaveValue("広げたテーマ"));
    expect(field.parentElement).toHaveClass("is-ai-landed");
    expect(signal?.aborted).toBe(false);
  });

  it("lands in the composer even when the result arrives while the page is closed", async () => {
    const user = userEvent.setup();
    let resolve: (value: { theme: string }) => void = () => {};
    vi.spyOn(api, "suggestTheme").mockImplementation(() => new Promise((done) => (resolve = done)));
    render(<Studio session={new ProjectEditSession(() => {})} onNotice={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /おまかせ台本/ }));
    await user.click(screen.getByRole("button", { name: "tab" }));
    await act(async () => resolve({ theme: "留守中のテーマ" }));
    expect(screen.getByTestId("theme")).toHaveTextContent("留守中のテーマ");
  });

  it("aborts without applying anything or showing a notice when the project is replaced", async () => {
    const user = userEvent.setup();
    const session = new ProjectEditSession(() => {});
    const onNotice = vi.fn();
    let signal: AbortSignal | undefined;
    vi.spyOn(api, "suggestTheme").mockImplementation((_payload, given) => {
      signal = given;
      return new Promise((_resolve, reject) => given?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
    });
    render(<Studio session={session} onNotice={onNotice} />);
    await user.click(screen.getByRole("button", { name: /アイディアを広げる/ }));
    await screen.findByRole("button", { name: /アイディアを広げる: 考え中/ });

    act(() => session.replace(null));

    await waitFor(() => expect(screen.getByTestId("busy")).toBeEmptyDOMElement());
    expect(signal?.aborted).toBe(true);
    expect(screen.getByTestId("theme")).toHaveTextContent("元のテーマ");
    expect(onNotice).not.toHaveBeenCalled();
    expect(screen.getByRole("textbox", { name: "テーマ／状況" })).not.toHaveAttribute("readonly");
  });

  it("never clears the busy lock of another feature when the run ends", async () => {
    const user = userEvent.setup();
    let resolve: (value: { theme: string }) => void = () => {};
    vi.spyOn(api, "suggestTheme").mockImplementation(() => new Promise((done) => (resolve = done)));
    render(<Studio session={new ProjectEditSession(() => {})} onNotice={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /アイディアを広げる/ }));
    expect(screen.getByTestId("busy")).toHaveTextContent("theme-suggestion");
    await user.click(screen.getByRole("button", { name: "other" }));
    await act(async () => resolve({ theme: "広げたテーマ" }));
    expect(screen.getByTestId("busy")).toHaveTextContent("character-profile-suggestion");
  });

  it("keeps 生成 disabled while a theme run is in flight even if another feature took and released the lock", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "suggestTheme").mockImplementation(() => new Promise(() => undefined));
    render(<Studio session={new ProjectEditSession(() => {})} onNotice={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /アイディアを広げる/ }));
    await user.click(screen.getByRole("button", { name: "other" }));
    await user.click(screen.getByRole("button", { name: "release" }));
    expect(screen.getByTestId("busy")).toBeEmptyDOMElement();
    expect(screen.getByRole("button", { name: /台本案を生成する/ })).toBeDisabled();
  });

  it("keeps the existing behaviour under another feature's lock: theme buttons enabled, 生成 answers with its notice", async () => {
    const user = userEvent.setup();
    const onNotice = vi.fn();
    render(<Studio session={new ProjectEditSession(() => {})} onNotice={onNotice} />);
    await user.click(screen.getByRole("button", { name: "other" }));
    expect(screen.getByRole("button", { name: /アイディアを広げる/ })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: /台本案を生成する/ }));
    expect(onNotice).toHaveBeenCalledWith("ほかの処理が完了してからAI台本を開始してください。");
  });
});
