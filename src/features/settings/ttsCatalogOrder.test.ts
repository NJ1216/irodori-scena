import { describe, expect, it } from "vitest";
import type { TtsCatalogItem } from "../../types";
import { isNewestTtsModel, orderTtsCatalogForDisplay } from "./ttsCatalogOrder";

const model = (id: string, generation: string, recommendedOrder?: number) => ({ id, generation, recommendedOrder }) as TtsCatalogItem;

describe("newest model rule", () => {
  it("marks only the v5 generation", () => {
    expect(isNewestTtsModel(model("a", "v5"))).toBe(true);
    for (const generation of ["v4", "v4.1", "v4.1-mf", "v3"]) expect(isNewestTtsModel(model("b", generation))).toBe(false);
  });
});

describe("add-model list display order", () => {
  it("shows v5 first and keeps the rest in recommendedOrder without changing the input", () => {
    const items = [model("v4", "v4", 3), model("v41", "v4.1", 1), model("v5", "v5", 8), model("mf", "v4.1-mf", 2), model("none", "v3")];
    expect(orderTtsCatalogForDisplay(items).map((item) => item.id)).toEqual(["v5", "v41", "mf", "v4", "none"]);
    expect(items.map((item) => item.id)).toEqual(["v4", "v41", "v5", "mf", "none"]);
    expect(items.find((item) => item.id === "v5")?.recommendedOrder).toBe(8);
  });
});
