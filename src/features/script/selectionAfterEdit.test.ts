import { afterEach, describe, expect, it, vi } from "vitest";
import { clearKeptRange, keepRangeSelectedAfterEdit, takeKeptRange } from "./selectionAfterEdit";

afterEach(() => {
  clearKeptRange();
  vi.useRealTimers();
});

describe("takeKeptRange", () => {
  it("gives the range once for exactly the requested text", () => {
    keepRangeSelectedAfterEdit("あ[calm]い", 6, 7);
    expect(takeKeptRange("あ")).toBeNull();
    expect(takeKeptRange("あ[calm]い")).toEqual({ start: 6, end: 7 });
    expect(takeKeptRange("あ[calm]い")).toBeNull();
  });
  it("expires after two seconds", () => {
    vi.useFakeTimers();
    keepRangeSelectedAfterEdit("あ", 0, 1);
    vi.advanceTimersByTime(2_500);
    expect(takeKeptRange("あ")).toBeNull();
  });
  it("forgets a cleared request", () => {
    keepRangeSelectedAfterEdit("あ", 0, 1);
    clearKeptRange();
    expect(takeKeptRange("あ")).toBeNull();
  });
});
