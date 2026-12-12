import { describe, expect, it } from "vitest";
import type { DraftCastSettings } from "../studio/types";
import { draftCastSettingsFor, draftCastSettingsRequest } from "./draftCastSettings";

const settings: Record<string, DraftCastSettings> = {
  a: { emojiExpressions: true, tagExpressions: false, soundTags: false, scopeTags: false, fillerRichness: false, appearancePriority: "main" },
  b: { emojiExpressions: false, tagExpressions: true, soundTags: true, scopeTags: false, fillerRichness: true, appearancePriority: "standard" },
};

describe("draftCastSettingsRequest", () => {
  it("keeps the v4.1 payload keys exactly when the model uses emoji", () => {
    expect(draftCastSettingsRequest(["a", "b", "c"], settings)).toEqual({
      a: { emoji_expressions: true, filler_richness: false, appearance_priority: "main" },
      b: { emoji_expressions: false, filler_richness: true, appearance_priority: "standard" },
      c: { emoji_expressions: false, filler_richness: false, appearance_priority: "standard" },
    });
    expect(draftCastSettingsRequest(["a"], settings, "emoji")).toEqual(draftCastSettingsRequest(["a"], settings));
  });

  it("adds the per-cast tag switches, on by default for a cast with no saved choice, when the model uses tags", () => {
    const request = draftCastSettingsRequest(["a", "b", "c"], settings, "tags");
    expect(request.a).toMatchObject({ tag_expressions: false, emoji_expressions: false });
    expect(request.b).toMatchObject({ tag_expressions: true, sound_tags: true, scope_tags: false, filler_richness: true });
    expect(request.a).toMatchObject({ sound_tags: false, scope_tags: false });
    expect(request.c).toMatchObject({ tag_expressions: true, sound_tags: true, scope_tags: true, emoji_expressions: false });
  });

  it("leaves the sound and scope switches out for the script assistant, which has one switch for every kind", () => {
    expect(draftCastSettingsRequest(["b"], settings, "tags", false).b).toEqual({ emoji_expressions: false, filler_richness: true, appearance_priority: "standard", tag_expressions: true });
  });

  it("defaults an unseen cast to the tag switches on and the emoji switch off", () => {
    expect(draftCastSettingsFor({}, "x")).toEqual({ emojiExpressions: false, tagExpressions: true, soundTags: true, scopeTags: true, fillerRichness: false, appearancePriority: "standard" });
  });
});
