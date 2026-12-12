import { describe, expect, it } from "vitest";
import type { DialogueLine, StudioProject } from "../../types";
import { adjustSelectedLineNumericField, adjustedLineNumericValue, setSelectedLineNumericField } from "./lineNumericBatch";

const V5_RANGE = { min: 0.5, max: 2 };
const V41_RANGE = { min: 0.7, max: 1.35 };

function line(id: string, patch: Partial<DialogueLine> = {}): DialogueLine {
  return { id, characterId: "cast", text: id, stageDirection: "", takes: [], selectedTakeId: null, ...patch };
}

function project(lines: DialogueLine[]): StudioProject {
  return {
    scenes: [{ id: "scene", title: "Scene", lines }],
    settings: { speechRate: 1, textCfg: 1.5, voiceCfg: 2, captionCfg: 3 },
  } as StudioProject;
}

describe("adjustSelectedLineNumericField", () => {
  it("steps every selected speech rate from its own explicit or inherited value", () => {
    const updated = adjustSelectedLineNumericField(project([line("one"), line("two", { speechRate: 0.9 }), line("three", { speechRate: 1.4 })]), ["one", "two"], "speechRate", [1]);
    expect(updated.scenes[0].lines.map((item) => item.speechRate)).toEqual([1.05, 0.95, 1.4]);
  });

  it("applies a deferred arrow sequence once while preserving each line's clamping", () => {
    const updated = adjustSelectedLineNumericField(project([line("one", { speechRate: 1.95 }), line("two", { speechRate: 0.9 })]), ["one", "two"], "speechRate", [1, 1, -1], V5_RANGE);
    expect(updated.scenes[0].lines.map((item) => item.speechRate)).toEqual([1.95, 0.95]);
  });

  it("keeps v4.1 batch steps inside 0.7-1.35 and leaves unselected stored values alone", () => {
    const updated = adjustSelectedLineNumericField(project([line("one", { speechRate: 1.3 }), line("two", { speechRate: 0.75 }), line("three", { speechRate: 1.8 })]), ["one", "two"], "speechRate", [1, 1], V41_RANGE);
    expect(updated.scenes[0].lines.map((item) => item.speechRate)).toEqual([1.35, 0.85, 1.8]);
    expect(adjustSelectedLineNumericField(project([line("one", { speechRate: 0.75 })]), ["one"], "speechRate", [-1, -1], V41_RANGE).scenes[0].lines[0].speechRate).toBe(0.7);
  });

  it("never snaps an out-of-range stored value: only a step that ends inside the range writes", () => {
    const stored = project([line("high", { speechRate: 1.8 }), line("low", { speechRate: 0.5 }), line("edge", { speechRate: 1.4 })]);
    const up = adjustSelectedLineNumericField(stored, ["high", "low", "edge"], "speechRate", [1], V41_RANGE);
    expect(up.scenes[0].lines.map((item) => item.speechRate)).toEqual([1.8, 0.5, 1.4]);
    const down = adjustSelectedLineNumericField(stored, ["high", "low", "edge"], "speechRate", [-1], V41_RANGE);
    expect(down.scenes[0].lines.map((item) => item.speechRate)).toEqual([1.8, 0.5, 1.35]);
    const inherited = { ...stored, settings: { ...stored.settings, speechRate: 1.8 } } as StudioProject;
    expect(adjustSelectedLineNumericField(inherited, ["high"], "speechRate", [1], V41_RANGE).scenes[0].lines[0].speechRate).toBe(1.8);
    expect(adjustedLineNumericValue("speechRate", undefined, 1.8, 1, V41_RANGE)).toBeUndefined(); // an inherited value stays inherited
  });

  it.each([
    ["textCfg", 1.6],
    ["voiceCfg", 2.1],
    ["captionCfg", 3.1],
  ] as const)("steps inherited %s values", (field, expected) => {
    const updated = adjustSelectedLineNumericField(project([line("one"), line("two")]), ["one", "two"], field, [1]);
    expect(updated.scenes[0].lines.map((item) => item[field])).toEqual([expected, expected]);
  });

  it("clamps values to each field's supported range", () => {
    expect(adjustedLineNumericValue("speechRate", 2, 1, 1, V5_RANGE)).toBe(2);
    expect(adjustedLineNumericValue("speechRate", 0.5, 1, -1, V5_RANGE)).toBe(0.5);
    expect(adjustedLineNumericValue("speechRate", 1.6, 1, 1)).toBe(1.65); // an unknown engine restricts nothing beyond the stored range
    expect(adjustedLineNumericValue("speechRate", 2, 1, 1)).toBe(2);
    expect(adjustedLineNumericValue("speechRate", 0.7, 1, -1, V41_RANGE)).toBe(0.7);
    expect(adjustedLineNumericValue("textCfg", 10, 3, 1)).toBe(10);
    expect(adjustedLineNumericValue("captionCfg", 0, 3, -1)).toBe(0);
  });
});

describe("setSelectedLineNumericField", () => {
  it("sets the same explicit value on every selected line", () => {
    const updated = setSelectedLineNumericField(project([line("one"), line("two", { voiceCfg: 7 }), line("three")]), ["one", "two"], "voiceCfg", 4.5);
    expect(updated.scenes[0].lines.map((item) => item.voiceCfg)).toEqual([4.5, 4.5, undefined]);
  });

  it("resets every selected line to its shared value", () => {
    const updated = setSelectedLineNumericField(project([line("one", { speechRate: 0.8 }), line("two", { speechRate: 1.4 }), line("three", { speechRate: 1.8 })]), ["one", "two"], "speechRate", undefined);
    expect(updated.scenes[0].lines.map((item) => item.speechRate)).toEqual([undefined, undefined, 1.8]);
  });
});

describe("v5 CFG keys in batch adjustment", () => {
  it("steps styleCfg and tagCfg from the project value or the scale fallback", () => {
    const base = { ...project([line("one"), line("two", { tagCfg: 2 })]), settings: { speechRate: 1, styleCfg: 6 } } as StudioProject;
    const styled = adjustSelectedLineNumericField(base, ["one"], "styleCfg", [1]);
    expect(styled.scenes[0].lines[0].styleCfg).toBe(6.1);
    const tagged = adjustSelectedLineNumericField(base, ["one", "two"], "tagCfg", [-1]);
    expect(tagged.scenes[0].lines.map((item) => item.tagCfg)).toEqual([4.9, 1.9]);
    expect(setSelectedLineNumericField(base, ["one"], "tagCfg", 3).scenes[0].lines[0].tagCfg).toBe(3);
  });
});
