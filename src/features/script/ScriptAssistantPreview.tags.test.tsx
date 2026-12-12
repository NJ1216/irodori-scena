// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Character } from "../../types";
import type { ScriptAssistantGroup } from "./scriptAssistantTypes";
import { ScriptAssistantPreview } from "./ScriptAssistantPreview";

const TEXT = "[calm]おはよう、<whisper>今日も</whisper>いい天気。[soft chuckle]";

const group = (freeTags: Array<{ tag: string; reason: string }>, atomic = false): ScriptAssistantGroup => ({
  id: "group-1",
  sceneId: "scene-1",
  sceneTitle: "駅前",
  atomic,
  contiguous: true,
  originalRows: [{ id: "line-1", characterId: "cast-a", characterName: "彩", text: "[shy]元の台詞", stageDirection: "", enabled: true, hasTakes: false }],
  rows: [{ id: "row-1", originalLineId: "line-1", characterId: "cast-a", characterName: "彩", text: TEXT, stageDirection: "穏やかに", speechRate: 1, gapSeconds: 0.7, freeTags }],
  warnings: [],
});

const characters = [{ id: "cast-a", name: "彩", profile: "", voiceKeywords: "", referenceAudioUrl: "", referenceFile: "", createdAt: 1 }] as Character[];
const free = [{ tag: "soft chuckle", reason: "小さく笑う" }];

function show(value: ScriptAssistantGroup, expressionControl?: "emoji" | "tags") {
  return render(<ScriptAssistantPreview groups={[value]} characters={characters} acceptedRows={new Set()} acceptedGroups={new Set()} onRowsChange={() => {}} onGroupsChange={() => {}} expressionControl={expressionControl} />);
}

describe("ScriptAssistantPreview on a tags job", () => {
  it("draws the proposed text with read-only chips and a scope band", () => {
    const { container } = show(group(free), "tags");
    const proposed = container.querySelector(".is-proposed .script-assistant-dialogue") as HTMLElement;
    expect(proposed.querySelectorAll(".line-chip")).toHaveLength(1);
    expect(proposed.querySelector('.line-delivery-text[data-raw="[calm]"]')).not.toBeNull();
    expect(proposed.querySelector('.scope-band[data-scope="whisper"]')).not.toBeNull();
    expect(proposed.querySelector("[contenteditable]:not([contenteditable=false])")).toBeNull();
    expect(proposed).not.toHaveTextContent("[calm]");
  });

  it("draws the original text with its own chips too", () => {
    const { container } = show(group(free), "tags");
    expect(container.querySelector(".is-original .line-delivery-text")).toHaveAttribute("data-raw", "[shy]");
  });

  it("marks a proposed free tag with the dashed variant and its reason on hover", async () => {
    const { container } = show(group(free), "tags");
    const chip = container.querySelector('.is-proposed .line-chip[data-raw="[soft chuckle]"]') as HTMLElement;
    expect(chip).toHaveClass("is-free");
    expect(chip).toHaveAttribute("data-scena-tooltip", "自由タグ　小さく笑う");
    expect(container.querySelector('.line-delivery-text[data-raw="[calm]"]')).not.toBeNull();
    const before = container.innerHTML;
    await userEvent.hover(chip);
    expect(container.innerHTML).toBe(before);
  });

  it("shows the free tag count in the group heading only when there are free tags", () => {
    const first = show(group(free), "tags");
    expect(within(first.container.querySelector(".script-assistant-preview-heading") as HTMLElement).getByText("自由タグ 1件")).toBeVisible();
    first.unmount();
    show(group([]), "tags");
    expect(screen.queryByText(/自由タグ/)).toBeNull();
  });

  it("draws the atomic comparison with chips as well", () => {
    const { container } = show(group(free, true), "tags");
    const column = ".script-assistant-atomic-column";
    expect(container.querySelectorAll(`${column} .line-chip`).length).toBeGreaterThanOrEqual(1);
    expect(container.querySelectorAll(`${column} .line-delivery-text`).length).toBeGreaterThanOrEqual(2);
  });

  it("keeps a proposed free delivery tag with a reason as a dashed chip, not gold text", () => {
    const value = group([{ tag: "calm, foo", reason: "少し違う落ち着き" }]);
    value.rows[0].text = "[calm, foo]おはよう";
    const { container } = show(value, "tags");
    const chip = container.querySelector('.is-proposed .line-chip[data-raw="[calm, foo]"]') as HTMLElement;
    expect(chip).toHaveClass("is-free");
    expect(chip).toHaveAttribute("data-scena-tooltip", "自由タグ　少し違う落ち着き");
    expect(container.querySelector(".is-proposed .line-delivery-text")).toBeNull();
  });
});

describe("ScriptAssistantPreview with a free tag the author already wrote", () => {
  it("shows the author's identical free tag plain and only a new one with its reason", () => {
    const value = group([{ tag: "soft chuckle", reason: "小さく笑う" }]);
    value.originalRows[0].text = "元の台詞[soft chuckle]";
    value.rows[0].text = "新しい台詞[soft chuckle]";
    const { container } = show(value, "tags");
    expect(container.querySelector(".is-proposed .line-chip")).not.toHaveClass("is-free");
    expect(screen.queryByText(/自由タグ 1件/)).not.toBeNull(); // the model did propose it, so the count stays
    const other = group([{ tag: "deep sigh", reason: "ため息" }]);
    other.originalRows[0].text = "元の台詞[soft chuckle]";
    other.rows[0].text = "新しい台詞[deep sigh]";
    const second = show(other, "tags");
    expect(second.container.querySelector('.is-proposed .line-chip[data-raw="[deep sigh]"]')).toHaveClass("is-free");
  });
});

describe("ScriptAssistantPreview with a free tag inside a collapsed chip group", () => {
  it("keeps the dashed variant and shows the reason for the free member", () => {
    const value = group([{ tag: "soft chuckle", reason: "小さく笑う" }]);
    value.rows[0].text = "[calm][shy][soft chuckle]おはよう";
    const { container } = show(value, "tags");
    const chip = container.querySelector(".is-proposed .line-chip") as HTMLElement;
    expect(chip).toHaveClass("is-free");
    expect(chip.getAttribute("data-scena-tooltip")).toContain("自由タグ　小さく笑う");
  });
});

describe("ScriptAssistantPreview with a proposed base delivery", () => {
  it("shows the base delivery as a read-only gold label before the proposed text", () => {
    const value = group([]);
    value.rows[0].baseDelivery = ["calm", "deadpan"];
    const { container } = show(value, "tags");
    const label = container.querySelector(".is-proposed .script-assistant-dialogue .line-delivery-text") as HTMLElement;
    expect(label).toHaveAttribute("data-raw", "[calm, deadpan]");
    expect(label).toHaveAttribute("data-scena-tooltip", "基本の話し方　calm, deadpan");
    expect(label.getAttribute("contenteditable")).toBe("false");
    expect(container.querySelector(".is-original .script-assistant-dialogue .line-delivery-text")?.getAttribute("data-raw")).toBe("[shy]");
  });

  it("shows no label without a base delivery, and none on a v4.1 job", () => {
    const bare = group([]);
    bare.rows[0].text = "おはよう";
    expect(show(bare, "tags").container.querySelector(".is-proposed .line-delivery-text")).toBeNull();
    const value = group([]);
    value.rows[0].baseDelivery = ["calm"];
    const plain = show(value);
    expect(plain.container.querySelector(".is-proposed .line-delivery-text")).toBeNull();
  });
});

describe("ScriptAssistantPreview on a v4.1 job", () => {
  it("keeps the text plain and shows no free tag count", () => {
    const { container } = show(group([]));
    expect(container.querySelector(".line-chip")).toBeNull();
    expect(screen.getByText(TEXT)).toBeVisible();
    expect(screen.queryByText(/自由タグ/)).toBeNull();
  });
});
