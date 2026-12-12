import { describe, expect, it } from "vitest";
import { addCustomBaseDelivery, toggleBaseDelivery } from "./baseDeliverySelection";

describe("toggleBaseDelivery", () => {
  it("appends in selection order and removes a chosen tag", () => {
    expect(toggleBaseDelivery([], "cheerful")).toEqual({ next: ["cheerful"] });
    expect(toggleBaseDelivery(["cheerful"], "cheerful, animated")).toEqual({ next: ["cheerful", "cheerful, animated"] });
    expect(toggleBaseDelivery(["a1", "cheerful"], "a1")).toEqual({ next: ["cheerful"] });
  });

  it("refuses a combination whose join passes 80 characters and keeps the list", () => {
    const long = "a".repeat(40);
    expect(toggleBaseDelivery([long], "b".repeat(40))).toEqual({ error: "too-long" });
  });
});

describe("addCustomBaseDelivery", () => {
  it("trims only and appends", () => {
    expect(addCustomBaseDelivery(["calm"], "  angry, cold ")).toEqual({ next: ["calm", "angry, cold"] });
  });

  it("refuses upper case, too short and unsupported characters without rewriting", () => {
    for (const draft of ["Angry", "a", "", "怒って", "calm!"]) expect(addCustomBaseDelivery([], draft)).toEqual({ error: "pattern" });
  });

  it("refuses a value that is already chosen and a join that is too long", () => {
    expect(addCustomBaseDelivery(["angry, cold"], "angry, cold")).toEqual({ error: "duplicate" });
    expect(addCustomBaseDelivery(["a".repeat(40)], "b".repeat(40))).toEqual({ error: "too-long" });
  });
});
