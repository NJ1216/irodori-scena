import { describe, expect, it } from "vitest";
import { clampToViewport } from "./viewportPosition";

describe("clampToViewport", () => {
  const size = { width: 100, height: 50 };
  it("keeps a box that fits where it was asked to be", () => {
    expect(clampToViewport(40, 30, size, 8)).toEqual({ left: 40, top: 30 });
  });
  it("pulls a box back inside the window with the margin", () => {
    expect(clampToViewport(-20, -5, size, 8)).toEqual({ left: 8, top: 8 });
    expect(clampToViewport(window.innerWidth, window.innerHeight, size, 8)).toEqual({ left: window.innerWidth - 108, top: window.innerHeight - 58 });
  });
  it("allows the window edge with a zero margin", () => {
    expect(clampToViewport(-1, -1, size, 0)).toEqual({ left: 0, top: 0 });
  });
});
