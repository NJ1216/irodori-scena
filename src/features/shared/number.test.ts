import { describe, expect, it } from "vitest";
import { clamp } from "./number";

describe("clamp", () => {
  it("keeps values inside the range and bounds values outside it", () => {
    expect(clamp(5, 0, 10)).toBe(5);
    expect(clamp(-1, 0, 10)).toBe(0);
    expect(clamp(11, 0, 10)).toBe(10);
  });
  it("returns the minimum when the range is inverted", () => {
    expect(clamp(5, 8, 2)).toBe(8);
  });
});
