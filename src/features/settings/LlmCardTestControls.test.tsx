import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LlmCardTestControls } from "./LlmCardTestControls";

const api = vi.hoisted(() => ({ startLlmCardTest: vi.fn(), llmCardTest: vi.fn(), cancelLlmCardTest: vi.fn() }));
vi.mock("../../api", () => ({ api }));

const testing = { id: "test-1", state: "running" };

beforeEach(() => {
  vi.resetAllMocks();
  api.startLlmCardTest.mockResolvedValue(testing);
  api.llmCardTest.mockImplementation(() => new Promise(() => undefined));
  api.cancelLlmCardTest.mockResolvedValue({ ...testing, state: "cancelled" });
});

async function startTest() {
  const onStatus = vi.fn();
  const view = render(<LlmCardTestControls cardId="card" onStatus={onStatus} onComplete={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "基本動作を確認" }));
  await screen.findByRole("button", { name: "確認を取り消す" });
  onStatus.mockClear();
  return { ...view, onStatus };
}

describe("LLM card test run belongs to its dialog", () => {
  it("cancels the running test on the server when the card dialog unmounts", async () => {
    const view = await startTest();
    view.unmount();
    await waitFor(() => expect(api.cancelLlmCardTest).toHaveBeenCalledWith("test-1"));
    expect(view.onStatus).not.toHaveBeenCalled();
  });

  it("does not cancel anything when no test is running", () => {
    const view = render(<LlmCardTestControls cardId="card" onStatus={vi.fn()} onComplete={vi.fn()} />);
    view.unmount();
    expect(api.cancelLlmCardTest).not.toHaveBeenCalled();
  });

  it("cancels a test whose start request was still pending when the dialog was left", async () => {
    let resolveStart!: (value: typeof testing) => void;
    api.startLlmCardTest.mockImplementation(() => new Promise((done) => (resolveStart = done)));
    const onStatus = vi.fn();
    const view = render(<LlmCardTestControls cardId="card" onStatus={onStatus} onComplete={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "基本動作を確認" }));
    onStatus.mockClear();
    view.unmount();
    await act(async () => resolveStart(testing));
    expect(api.cancelLlmCardTest).toHaveBeenCalledWith("test-1");
    expect(onStatus).not.toHaveBeenCalled();
  });
});
