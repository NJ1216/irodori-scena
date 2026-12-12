import { describe, expect, it } from "vitest";
import cases from "../../../tests/fixtures/tag-parts-cases.json" with { type: "json" };
import { baseDeliveryLabels, deliveryLabels, splitTagParts } from "./deliveryVocabulary";

describe("splitTagParts / deliveryLabels (shared fixture, also asserted in Python)", () => {
  for (const c of cases) {
    it(`splits "${c.tag}"`, () => {
      expect(splitTagParts(c.tag).map((p) => [p.tag, p.entry?.kind ?? null])).toEqual(c.parts);
      expect(deliveryLabels(c.tag)).toEqual(c.deliveryLabels);
    });
  }
});

describe("baseDeliveryLabels", () => {
  it("uses the entry label, else the delivery labels, else the value as written", () => {
    expect(baseDeliveryLabels(["calm, measured narration", "deadpan"])).toEqual(["ニュース原稿風", "棒読み"]);
    expect(baseDeliveryLabels(["calm, deadpan", "calm, soft breathy giggle", "ソフト"])).toEqual(["落ち着いて", "棒読み", "calm, soft breathy giggle", "ソフト"]);
    expect(baseDeliveryLabels(["soft breathy giggle"])).toEqual(["くすくす笑う"]);
    expect(baseDeliveryLabels([])).toEqual([]);
  });

  it("treats a stored value that is not a list of strings as not specified", () => {
    for (const stored of ["calm", [3], ["calm", 3], null, undefined, { 0: "calm" }]) expect(baseDeliveryLabels(stored)).toEqual([]);
  });

  it("leaves no empty label for an empty part of a comma tag", () => {
    expect(deliveryLabels("calm,,deadpan")).toEqual(["落ち着いて", "棒読み"]);
    expect(baseDeliveryLabels(["calm,,deadpan"])).toEqual(["落ち着いて", "棒読み"]);
  });
});
