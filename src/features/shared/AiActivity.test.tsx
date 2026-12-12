import { useState } from "react";
import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AI_CANCEL_ARM_MS, AI_LANDED_MS, AiActionButton, AiReceivingField } from "./AiActivity";
import { readStyle } from "./readStyle.fixture";
import { useAiLanded, useAiRun } from "./useAiRun";

const activityCss = readStyle("ai-activity.css");

afterEach(() => vi.useRealTimers());

describe("AiActionButton", () => {
  it("starts the action when idle and keeps its label", () => {
    const onClick = vi.fn();
    render(
      <AiActionButton running={false} onClick={onClick} onCancel={vi.fn()}>
        ✦ アイディアを広げる
      </AiActionButton>,
    );
    const button = screen.getByRole("button", { name: "✦ アイディアを広げる" });
    expect(button).not.toHaveAttribute("aria-busy");
    fireEvent.click(button);
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("shows 考え中… while running and cancels on press, even when other jobs disable the idle button", () => {
    vi.useFakeTimers();
    const onClick = vi.fn();
    const onCancel = vi.fn();
    render(
      <AiActionButton running disabled onClick={onClick} onCancel={onCancel}>
        ✦ アイディアを広げる
      </AiActionButton>,
    );
    act(() => void vi.advanceTimersByTime(AI_CANCEL_ARM_MS));
    const button = screen.getByRole("button", { name: "アイディアを広げる: 考え中。押すと中止します" });
    expect(button).toBeEnabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveClass("is-running", "can-cancel");
    expect(button.querySelector(".scena-ai-layer-run")).toHaveTextContent(/^考え中…$/);
    expect(button.querySelector(".scena-ai-layer-cancel")).toHaveTextContent("✕ 中止");
    expect(button.querySelector("svg.scena-ai-flow")).not.toBeNull();
    fireEvent.click(button);
    expect(onCancel).toHaveBeenCalledOnce();
    expect(onClick).not.toHaveBeenCalled();
  });

  it("adds the elapsed seconds from 5 s on and restarts from zero on the next run", () => {
    vi.useFakeTimers();
    const view = render(
      <AiActionButton running onClick={vi.fn()}>
        読みを推測
      </AiActionButton>,
    );
    const label = () => view.container.querySelector(".scena-ai-layer-run");
    act(() => void vi.advanceTimersByTime(4_900));
    expect(label()).toHaveTextContent(/^考え中…$/);
    act(() => void vi.advanceTimersByTime(1_200));
    expect(label()).toHaveTextContent("考え中… 6秒");
    view.rerender(
      <AiActionButton running={false} onClick={vi.fn()}>
        読みを推測
      </AiActionButton>,
    );
    expect(label()).toBeNull();
    view.rerender(
      <AiActionButton running onClick={vi.fn()}>
        読みを推測
      </AiActionButton>,
    );
    act(() => void vi.advanceTimersByTime(1_000));
    expect(label()).toHaveTextContent(/^考え中…$/);
  });
});

describe("AiActionButton cancel arming and name", () => {
  it("counts from the given start when a run outlives the button", () => {
    vi.useFakeTimers();
    vi.setSystemTime(100_000);
    render(
      <AiActionButton running startedAt={100_000 - 12_000} onClick={vi.fn()} onCancel={vi.fn()}>
        ✦ アイディアを広げる
      </AiActionButton>,
    );
    expect(screen.getByRole("button", { name: "アイディアを広げる: 考え中 12秒。押すと中止します" })).toBeInTheDocument();
  });

  it("ignores a fast second press of a double-click, then cancels once armed", () => {
    vi.useFakeTimers();
    const onCancel = vi.fn();
    function Harness() {
      const [running, setRunning] = useState(false);
      return (
        <AiActionButton running={running} onClick={() => setRunning(true)} onCancel={onCancel}>
          ✦ アイディアを広げる
        </AiActionButton>
      );
    }
    render(<Harness />);
    const button = screen.getByRole("button");
    fireEvent.click(button);
    act(() => void vi.advanceTimersByTime(120));
    fireEvent.click(button);
    expect(onCancel).not.toHaveBeenCalled();
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).not.toHaveClass("can-cancel");
    expect(button.querySelector(".scena-ai-layer-cancel")).toBeNull();
    act(() => void vi.advanceTimersByTime(AI_CANCEL_ARM_MS));
    expect(button).toHaveClass("can-cancel");
    fireEvent.click(button);
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it("starts again on an immediate idle re-press after a run that failed at once", () => {
    vi.useFakeTimers();
    const onClick = vi.fn();
    const view = render(
      <AiActionButton running={false} onClick={onClick} onCancel={vi.fn()}>
        ✦ アイディアを広げる
      </AiActionButton>,
    );
    fireEvent.click(screen.getByRole("button"));
    view.rerender(
      <AiActionButton running onClick={onClick} onCancel={vi.fn()}>
        ✦ アイディアを広げる
      </AiActionButton>,
    );
    view.rerender(
      <AiActionButton running={false} onClick={onClick} onCancel={vi.fn()}>
        ✦ アイディアを広げる
      </AiActionButton>,
    );
    act(() => void vi.advanceTimersByTime(50));
    fireEvent.click(screen.getByRole("button"));
    expect(onClick).toHaveBeenCalledTimes(2);
  });

  it("names the action and the elapsed time while running", () => {
    vi.useFakeTimers();
    render(
      <AiActionButton running onClick={vi.fn()} onCancel={vi.fn()}>
        ✦ アイディアを広げる
      </AiActionButton>,
    );
    expect(screen.getByRole("button")).toHaveAccessibleName("アイディアを広げる: 考え中");
    act(() => void vi.advanceTimersByTime(12_100));
    expect(screen.getByRole("button")).toHaveAccessibleName("アイディアを広げる: 考え中 12秒。押すと中止します");
  });

  it("is not cancellable without onCancel: no cancel label and pressing does nothing", () => {
    const onClick = vi.fn();
    render(
      <AiActionButton running onClick={onClick}>
        読みを推測
      </AiActionButton>,
    );
    const button = screen.getByRole("button", { name: "読みを推測: 考え中" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).not.toHaveClass("can-cancel");
    expect(button.querySelector(".scena-ai-layer-cancel")).toBeNull();
    fireEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("keeps every label variant in one grid cell with a reserved running width", () => {
    render(
      <AiActionButton running={false} onClick={vi.fn()}>
        読みを推測
      </AiActionButton>,
    );
    const reserve = document.querySelector(".scena-ai-layer-reserve");
    expect(reserve).toHaveTextContent("考え中… 999秒");
    expect(reserve).toHaveAttribute("aria-hidden", "true");
  });
});

describe("AiReceivingField", () => {
  it("marks the field busy while running and highlights only a landed result", () => {
    const view = render(
      <AiReceivingField busy landed>
        <textarea readOnly />
      </AiReceivingField>,
    );
    const field = view.container.firstElementChild!;
    expect(field).toHaveClass("is-ai-busy");
    expect(field).not.toHaveClass("is-ai-landed");
    expect(field.querySelector("svg.scena-ai-flow")).not.toBeNull();
    view.rerender(
      <AiReceivingField busy={false} landed>
        <textarea />
      </AiReceivingField>,
    );
    expect(field).toHaveClass("is-ai-landed");
    expect(field).not.toHaveClass("is-ai-busy");
    expect(field.querySelector("svg")).toBeNull();
  });
});

describe("useAiRun", () => {
  it("reports the running key and the value of a finished run", async () => {
    const { result } = renderHook(() => useAiRun<"detail">());
    let finish: (value: string) => void = () => {};
    let outcome: Promise<unknown> = Promise.resolve();
    act(() => {
      outcome = result.current.run("detail", () => new Promise<string>((resolve) => (finish = resolve)));
    });
    expect(result.current.runningKey).toBe("detail");
    await act(async () => finish("案"));
    await expect(outcome).resolves.toEqual({ cancelled: false, value: "案" });
    expect(result.current.running).toBe(false);
  });

  it("resolves a cancelled run as cancelled, aborting the request signal", async () => {
    const { result } = renderHook(() => useAiRun());
    let signal: AbortSignal | undefined;
    let outcome: Promise<unknown> = Promise.resolve();
    act(() => {
      outcome = result.current.run("detail", (given) => {
        signal = given;
        return new Promise((_resolve, reject) => given.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
      });
    });
    await act(async () => result.current.cancel());
    await expect(outcome).resolves.toEqual({ cancelled: true });
    expect(signal?.aborted).toBe(true);
    expect(result.current.runningKey).toBeNull();
  });

  it("returns to idle at once when cancelled while the work still waits, and the work then sees the abort", async () => {
    const { result } = renderHook(() => useAiRun());
    let releaseSave: () => void = () => {};
    const request = vi.fn();
    let outcome: Promise<unknown> = Promise.resolve();
    act(() => {
      outcome = result.current.run("refine", async (signal) => {
        await new Promise<void>((resolve) => (releaseSave = resolve));
        if (signal.aborted) return undefined;
        return request();
      });
    });
    await act(async () => result.current.cancel());
    await expect(outcome).resolves.toEqual({ cancelled: true });
    expect(result.current.runningKey).toBeNull();
    await act(async () => releaseSave());
    expect(request).not.toHaveBeenCalled();
  });

  it("aborts the request in flight when the screen unmounts", () => {
    const { result, unmount } = renderHook(() => useAiRun());
    let signal: AbortSignal | undefined;
    act(() => {
      void result.current.run("detail", (given) => {
        signal = given;
        return new Promise(() => {});
      });
    });
    unmount();
    expect(signal?.aborted).toBe(true);
  });

  it("returns to idle when the work throws before returning a promise", async () => {
    const { result } = renderHook(() => useAiRun());
    await act(async () => {
      await expect(
        result.current.run("detail", () => {
          throw new Error("bad payload");
        }),
      ).rejects.toThrow("bad payload");
    });
    expect(result.current.runningKey).toBeNull();
  });

  it("passes a real failure through", async () => {
    const { result } = renderHook(() => useAiRun());
    await act(async () => {
      await expect(result.current.run("detail", () => Promise.reject(new Error("LLM failed")))).rejects.toThrow("LLM failed");
    });
    expect(result.current.running).toBe(false);
  });
});

describe("useAiLanded", () => {
  it("turns on for the highlight time only", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useAiLanded());
    act(() => result.current.pulse());
    expect(result.current.landed).toBe(true);
    act(() => void vi.advanceTimersByTime(AI_LANDED_MS - 1));
    expect(result.current.landed).toBe(true);
    act(() => void vi.advanceTimersByTime(1));
    expect(result.current.landed).toBe(false);
  });

  it("clears its timer on unmount", () => {
    vi.useFakeTimers();
    const { result, unmount } = renderHook(() => useAiLanded());
    act(() => result.current.pulse());
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("reduced motion", () => {
  it("stops every animation and the flowing dash, leaving colour only", () => {
    const block = activityCss.slice(activityCss.indexOf("@media (prefers-reduced-motion: reduce)"));
    expect(block).toMatch(/\.scena-ai-dots > i,\s*\.scena-ai-flow rect,\s*\.scena-ai-receiving\.is-ai-landed > :first-child \{\s*animation: none;/);
    expect(block).toMatch(/\.scena-ai-flow,\s*\.scena-ai-receiving > \.scena-ai-flow \{\s*stroke-dasharray: none;/);
    expect(block).toMatch(/\.scena-ai-dots > i \{\s*width: 1\.35em;/);
  });

  it("changes only colour on hover and focus, never position or size", () => {
    const hoverRules = [...activityCss.matchAll(/[^}]*:(?:hover|focus-visible)[^{]*\{([^}]*)\}/g)].map((match) => match[1]);
    expect(hoverRules.length).toBeGreaterThan(0);
    for (const rule of hoverRules) expect(rule).not.toMatch(/transform|width|height|padding|margin|border-width|inset|top|left/);
  });
});
