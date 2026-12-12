import type { ButtonHTMLAttributes, ReactNode } from "react";
import type { ExpressionEntry, VocabularyEntry } from "./expressionCatalog";
import { VariantBubble } from "./VariantBubble";
import { useVariantBubble } from "./useVariantBubble";

function groupBy(entries: readonly ExpressionEntry[], key: (entry: ExpressionEntry) => string) {
  const groups = new Map<string, ExpressionEntry[]>();
  for (const entry of entries) groups.set(key(entry), [...(groups.get(key(entry)) ?? []), entry]);
  return [...groups];
}

type Props = {
  entries: readonly ExpressionEntry[];
  /** Renders one chip; itemProps carries the bubble wiring of an item that has variants (empty for variants and plain items). */
  renderItem: (entry: VocabularyEntry, itemProps: Partial<ButtonHTMLAttributes<HTMLButtonElement>>) => ReactNode;
  labelColor?: (family: string) => string;
  /** Select mode: reports whether an item or variant is chosen, which adds aria-pressed to its chip. Omit for insert mode. */
  pressed?: (entry: VocabularyEntry) => boolean;
};

/** Family rows of items; an item with variants opens the variant bubble holding its finer tags. */
export function ExpressionFamilyRows({ entries, renderItem, labelColor, pressed }: Props) {
  const bubble = useVariantBubble();
  const withPressed = (entry: VocabularyEntry, itemProps: Partial<ButtonHTMLAttributes<HTMLButtonElement>>) => renderItem(entry, pressed ? { ...itemProps, "aria-pressed": pressed(entry) } : itemProps);
  const open = bubble.openTag === null ? undefined : entries.find((entry) => entry.tag === bubble.openTag);
  const variantEntries = (item: ExpressionEntry): VocabularyEntry[] => {
    const { variants, ...base } = item;
    return (variants ?? []).map((variant) => ({ ...base, ...variant, parentTag: item.tag }));
  };
  return (
    <>
      {groupBy(entries, (entry) => entry.family).map(([family, items]) => (
        <div key={family} className="expression-family-row">
          <span className="expression-family-label" style={{ background: labelColor?.(family) ?? `var(--scena-expression-${items[0].colorKey}-fg)` }}>
            {family}
          </span>
          <div className="expression-chip-flow">{items.map((entry) => withPressed(entry, bubble.itemProps(entry)))}</div>
        </div>
      ))}
      {open?.variants && bubble.anchor && (
        <VariantBubble {...bubble.bubbleProps} entry={open} anchor={bubble.anchor} id={bubble.bubbleId} onAnchorGone={bubble.close}>
          {variantEntries(open).map((variant) => withPressed(variant, {}))}
        </VariantBubble>
      )}
    </>
  );
}
