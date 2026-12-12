import vocabulary from "../../../server/catalogs/expression-tags.json" with { type: "json" };

export type ExpressionKind = "delivery" | "sound" | "scope";

export type ExpressionVariant = { label: string; tag: string };

export type ExpressionEntry = {
  kind: ExpressionKind;
  /** English tag (stored and sent); scope names for kind "scope". */
  tag: string;
  /** Japanese display label. */
  label: string;
  family: string;
  colorKey: string;
  /** Row group, used by the scope tab only. */
  group?: string;
  /** Finer tags of this item (delivery only), shown in the variant bubble. */
  variants?: readonly ExpressionVariant[];
};

/** An item or a variant; a variant carries its item's kind, family and colour and names the item in parentTag. */
export type VocabularyEntry = Omit<ExpressionEntry, "variants"> & { parentTag?: string };

export const FREE_TAG_PATTERN = new RegExp(vocabulary.freeTagPattern);

export const SCOPE_TAGS = ["whisper", "soft", "slow", "fast", "forceful", "emphasis", "stress"] as const;

/** Built from the vocabulary shared with the server (server/catalogs/expression-tags.json). */
export const EXPRESSION_ENTRIES: readonly ExpressionEntry[] = vocabulary.entries as ExpressionEntry[];

/** Items, each followed by its variants, in catalog order, for one kind. */
export function vocabularyOf(kind: ExpressionKind): VocabularyEntry[] {
  return EXPRESSION_ENTRIES.filter((entry) => entry.kind === kind).flatMap(({ variants, ...item }) => [item, ...(variants ?? []).map((variant) => ({ ...item, ...variant, parentTag: item.tag }))]);
}

/** Every non-scope item and variant by tag. */
export const TAG_ENTRIES: ReadonlyMap<string, VocabularyEntry> = new Map((["delivery", "sound"] as const).flatMap(vocabularyOf).map((entry) => [entry.tag, entry]));

/** Case-insensitive match on label or tag over items and variants; an empty query returns the items only. */
export function searchExpressions(query: string): VocabularyEntry[] {
  const q = query.trim().toLowerCase();
  if (!q) return EXPRESSION_ENTRIES.map(({ variants: _variants, ...item }) => item);
  return (["delivery", "sound", "scope"] as const).flatMap(vocabularyOf).filter((entry) => entry.label.toLowerCase().includes(q) || entry.tag.toLowerCase().includes(q));
}
