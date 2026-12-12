import type { ExpressionControl } from "../draft/draftCastSettings";
import type { Setting } from "./aiDirectionLines";

type Switches = Record<Setting, boolean>;
type Input = { control: ExpressionControl; selected: Switches; removed: Switches; castIds: string[]; castEmoji: Record<string, boolean>; castTag: Record<string, boolean> };

/** Whether the expression items add anything. A tags model needs one of the three tag kinds added and a cast whose single tag switch is on (default off). */
export function expressionActivity(tags: boolean, selected: Switches, castIds: string[], castEmoji: Record<string, boolean>, castTag: Record<string, boolean>) {
  const tagKindAdded = selected.emoji || selected.sound || selected.scope;
  return {
    emojiActive: !tags && selected.emoji && castIds.some((id) => castEmoji[id] ?? true),
    tagActive: tags && tagKindAdded && castIds.some((id) => castTag[id] ?? false),
    /** The per-cast step is shown while the item that owns it is being added. */
    castStep: tags ? tagKindAdded : selected.emoji,
  };
}

/** The expression fields of the direction request: v4.1 keys on an emoji model, the tag keys (never both) on a tags model. */
export function directionExpressionFields({ control, selected, removed, castIds, castEmoji, castTag }: Input) {
  const tags = control === "tags";
  const { emojiActive, tagActive, castStep } = expressionActivity(tags, selected, castIds, castEmoji, castTag);
  if (tags) {
    return {
      emoji_expressions: false,
      tag_expressions: tagActive && selected.emoji,
      sound_tags: tagActive && selected.sound,
      scope_tags: tagActive && selected.scope,
      cast_settings: castStep ? Object.fromEntries(castIds.map((id) => [id, { tag_expressions: castTag[id] ?? false }])) : {},
      remove_emoji_expressions: false,
      remove_tag_expressions: removed.emoji,
      remove_sound_tags: removed.sound,
      remove_scope_tags: removed.scope,
    };
  }
  return {
    emoji_expressions: emojiActive,
    cast_settings: selected.emoji ? Object.fromEntries(castIds.map((id) => [id, { emoji_expressions: castEmoji[id] ?? true }])) : {},
    remove_emoji_expressions: removed.emoji,
  };
}
