import type { DraftCastSettings } from "../studio/types";

export type ExpressionControl = "emoji" | "tags";

export function draftCastSettingsFor(settings: Record<string, DraftCastSettings>, characterId: string): DraftCastSettings {
  return settings[characterId] ?? { emojiExpressions: false, tagExpressions: false, soundTags: false, scopeTags: false, fillerRichness: false, appearancePriority: "standard" };
}

/** v4.1 keeps its exact payload keys; `tag_expressions`, `sound_tags` and `scope_tags` are added only when the selected model is controlled by tags; the script assistant has one switch for every kind, so it passes `splitTagKinds` false. */
export function draftCastSettingsRequest(selectedIds: string[], settings: Record<string, DraftCastSettings>, expressionControl: ExpressionControl = "emoji", splitTagKinds = true) {
  return Object.fromEntries(
    selectedIds.map((characterId) => {
      const value = draftCastSettingsFor(settings, characterId);
      // On a tags model the emoji switch is not sent: a value left over from a v4.1 form must not reach the job.
      const base = { emoji_expressions: expressionControl === "tags" ? false : value.emojiExpressions, filler_richness: value.fillerRichness, appearance_priority: value.appearancePriority };
      return [characterId, expressionControl === "tags" ? { ...base, tag_expressions: value.tagExpressions, ...(splitTagKinds ? { sound_tags: value.soundTags, scope_tags: value.scopeTags } : {}) } : base];
    }),
  );
}
