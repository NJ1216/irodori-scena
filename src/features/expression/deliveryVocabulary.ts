import { TAG_ENTRIES, type VocabularyEntry } from "./expressionCatalog";

export type TagPart = { tag: string; entry?: VocabularyEntry };

/** Separates the entries of a tag list shown in a tooltip or an accessible name (the 「・」 joiner was removed by the owner, 2026-12-12 JST). */
export const TAG_LIST_GAP = "　";

/** Delivery labels as the line shows them: one pair of full-width parentheses per label, with nothing between the pairs. */
export const parenthesizedLabels = (labels: string[]) => labels.map((label) => `（${label}）`).join("");

/**
 * Splits a comma tag into parts. Starting from each position, the longest run of pieces whose ", "-join is
 * a vocabulary tag becomes one part; a piece that starts no such run is one unknown part.
 * Twin of split_tag_parts in server/modules/expression_vocabulary.py, both pinned by tests/fixtures/tag-parts-cases.json.
 */
export function splitTagParts(tag: string): TagPart[] {
  const pieces = tag.split(",").map((piece) => piece.trim());
  const parts: TagPart[] = [];
  let index = 0;
  while (index < pieces.length) {
    let end = pieces.length;
    while (end > index && !TAG_ENTRIES.has(pieces.slice(index, end).join(", "))) end -= 1;
    if (end > index) {
      const joined = pieces.slice(index, end).join(", ");
      parts.push({ tag: joined, entry: TAG_ENTRIES.get(joined) });
      index = end;
    } else {
      parts.push({ tag: pieces[index] });
      index += 1;
    }
  }
  return parts;
}

/** Labels of a delivery tag (unknown parts stay as written); null when it has no delivery part or any sound part. */
export function deliveryLabels(tag: string): string[] | null {
  const parts = splitTagParts(tag);
  if (parts.some((part) => part.entry?.kind === "sound") || !parts.some((part) => part.entry?.kind === "delivery")) return null;
  return parts.filter((part) => part.tag !== "").map((part) => part.entry?.label ?? part.tag);
}

/** A stored base delivery as a display list: anything that is not a list of strings counts as 指定なし, and nothing is rewritten. */
export function storedBaseDelivery(value: unknown): string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string") ? (value as string[]) : [];
}

/** Display labels for stored base delivery values: the exact entry label, else the delivery labels, else the value as written. */
export function baseDeliveryLabels(values: unknown): string[] {
  return storedBaseDelivery(values).flatMap((value) => {
    const entry = TAG_ENTRIES.get(value);
    return entry ? [entry.label] : (deliveryLabels(value) ?? [value]);
  });
}
