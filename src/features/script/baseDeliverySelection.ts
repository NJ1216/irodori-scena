import { FREE_TAG_PATTERN } from "../expression/expressionCatalog";

export type SelectionResult = { next: string[] } | { error: "too-long" | "duplicate" | "pattern" };

/** The tag sent for a list; it must stay a valid free tag, as on the server. */
const joinFits = (values: readonly string[]) => FREE_TAG_PATTERN.test(values.join(", "));

/** Adds the tag at the end, or removes it when already chosen. */
export function toggleBaseDelivery(current: readonly string[], tag: string): SelectionResult {
  if (current.includes(tag)) return { next: current.filter((value) => value !== tag) };
  const next = [...current, tag];
  return joinFits(next) ? { next } : { error: "too-long" };
}

/** Adds a typed custom value. Only surrounding spaces are trimmed; the text is never lower-cased or rewritten. */
export function addCustomBaseDelivery(current: readonly string[], draft: string): SelectionResult {
  const value = draft.trim();
  if (!FREE_TAG_PATTERN.test(value)) return { error: "pattern" };
  if (current.includes(value)) return { error: "duplicate" };
  const next = [...current, value];
  return joinFits(next) ? { next } : { error: "too-long" };
}
