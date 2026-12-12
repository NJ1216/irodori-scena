import { describe, expect, it } from "vitest";
import vocabulary from "../../../server/catalogs/expression-tags.json" with { type: "json" };
import { PRE_JSON_ENTRIES } from "./expressionCatalogSnapshot";
import { EXPRESSION_ENTRIES, FREE_TAG_PATTERN, SCOPE_TAGS, TAG_ENTRIES, searchExpressions, vocabularyOf } from "./expressionCatalog";

const of = (k: string) => EXPRESSION_ENTRIES.filter((e) => e.kind === k);
const withoutVariants = ({ variants: _variants, ...entry }: (typeof EXPRESSION_ENTRIES)[number]) => entry;

describe("expression catalog", () => {
  it("equals the pre-JSON palette except the cheerful label, the variants and the 語り row", () => {
    const expected = PRE_JSON_ENTRIES.map((e) => (e.tag === "cheerful" ? { ...e, label: "楽しく" } : e));
    const narration = EXPRESSION_ENTRIES.filter((e) => e.family === "語り").map(withoutVariants);
    expect(EXPRESSION_ENTRIES.filter((e) => e.family !== "語り").map(withoutVariants)).toEqual(expected);
    expect(narration.map((e) => e.tag)).toEqual(["calm, measured narration", "deadpan"]);
    expect(of("delivery").at(-1)?.tag).toBe("deadpan");
  });
  it("is built from the shared vocabulary", () => {
    expect(EXPRESSION_ENTRIES).toEqual(vocabulary.entries);
    expect(FREE_TAG_PATTERN.source).toBe(vocabulary.freeTagPattern);
    expect([...SCOPE_TAGS]).toEqual(vocabulary.entries.filter((e) => e.kind === "scope").map((e) => e.tag));
  });
  it("has 33 delivery items with 10 variants, 15 sound and 7 scope entries", () => {
    expect([of("delivery").length, of("sound").length, of("scope").length]).toEqual([33, 15, 7]);
    expect(of("delivery").flatMap((e) => e.variants ?? [])).toHaveLength(10);
    expect(EXPRESSION_ENTRIES.filter((e) => e.kind !== "delivery").every((e) => !e.variants)).toBe(true);
  });
  it("lists items each followed by their variants, a variant inheriting its item", () => {
    const delivery = vocabularyOf("delivery");
    expect(delivery).toHaveLength(43);
    const at = delivery.findIndex((e) => e.tag === "cheerful");
    expect(delivery.slice(at, at + 5).map((e) => e.tag)).toEqual(["cheerful", "cheerful, animated", "upbeat", "lively", "enthusiastic"]);
    expect(delivery[at + 1]).toMatchObject({ kind: "delivery", family: "明るい", colorKey: "cheerful", parentTag: "cheerful", label: "元気に" });
    expect(delivery[at].parentTag).toBeUndefined();
    expect(TAG_ENTRIES.get("flat monotone")?.parentTag).toBe("deadpan");
    expect(TAG_ENTRIES.has("whisper")).toBe(false);
  });
  it("uses valid, unique tags", () => {
    const tags: string[] = [];
    for (const e of EXPRESSION_ENTRIES) {
      if (e.kind === "scope") expect(SCOPE_TAGS).toContain(e.tag);
      else expect(e.tag).toMatch(FREE_TAG_PATTERN);
      tags.push(e.tag, ...(e.variants ?? []).map((v) => v.tag));
    }
    for (const v of EXPRESSION_ENTRIES.flatMap((e) => e.variants ?? [])) expect(v.tag).toMatch(FREE_TAG_PATTERN);
    expect(new Set(tags).size).toBe(tags.length);
  });
  it("keeps labels unique within a kind, variants included", () => {
    for (const k of ["delivery", "sound", "scope"] as const) {
      const labels = vocabularyOf(k).map((e) => e.label);
      expect(new Set(labels).size).toBe(labels.length);
    }
  });
  it("uses the specified colour keys", () => {
    expect(new Set(of("delivery").map((e) => e.colorKey))).toEqual(new Set(["calm", "cheerful", "shy", "uneasy", "serious", "anger", "sad", "neutral"]));
    expect(of("scope").map((e) => e.colorKey)).toEqual(["blue", "green", "purple", "yellow", "red", "orange", "deepred"]);
    expect(of("scope").every((e) => e.group)).toBe(true);
  });
  it("searches items and variants by tag and label, trimmed and case-insensitively", () => {
    expect(searchExpressions(" CALM ").map((e) => e.label)).toContain("落ち着いて");
    expect(searchExpressions("ため息").map((e) => e.tag)).toContain("soft breathy sigh");
    expect(searchExpressions("animated").map((e) => e.label)).toEqual(["元気に"]);
    expect(searchExpressions("楽しく").map((e) => e.tag)).toEqual(["cheerful"]);
    expect(searchExpressions("zzz")).toEqual([]);
    expect(searchExpressions("  ")).toHaveLength(55);
  });
});
