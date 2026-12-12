import type { ReactNode } from "react";

/** Final icon art drops in here as tag -> node. A tag without art shows no icon: the label alone carries it (the placeholder dot was removed, 2026-12-09). */
const EXPRESSION_ICONS: Readonly<Record<string, ReactNode>> = {};

export function expressionIcon(tag: string): ReactNode {
  return EXPRESSION_ICONS[tag] ?? null;
}
