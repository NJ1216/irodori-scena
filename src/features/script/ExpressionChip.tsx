import type { CSSProperties } from "react";
import type { ExpressionEntry } from "../expression/expressionCatalog";
import { TAG_LIST_GAP } from "../expression/deliveryVocabulary";
import { expressionIcon } from "../expression/expressionIcons";

/** `reason` is set only where a free tag is a proposal (the script assistant preview): the chip then draws dashed and hovers its reason. */
export type ChipItem = { raw: string; entry?: ExpressionEntry; reason?: string };

const tagOf = (raw: string) => raw.slice(1, -1);

/** Hover text: the Japanese label, two spaces, the English tag; a tag outside the catalog shows only itself. */
const hoverText = ({ raw, entry }: ChipItem) => (entry ? `${entry.label}  ${entry.tag}` : tagOf(raw));

const isProposedFree = ({ entry, reason }: ChipItem) => !entry && reason !== undefined;

const FREE_TAG_HOVER = "自由タグ　";

/** Hover of one tag: a proposed free tag shows its reason (W6), the others their label and tag. */
const itemHover = (item: ChipItem) => (isProposedFree(item) ? `${FREE_TAG_HOVER}${item.reason}` : hoverText(item));

function chipColors(colorKey: string) {
  return {
    "--chip-bg": `var(--scena-expression-${colorKey}-bg)`,
    "--chip-fg": `var(--scena-expression-${colorKey}-fg)`,
    "--chip-border": `var(--scena-expression-${colorKey}-border)`,
  } as CSSProperties;
}

function ChipBody({ raw, entry, label, hover, chain, free }: ChipItem & { label: string; hover: string; chain?: "start" | "end"; free?: boolean }) {
  const icon = entry ? expressionIcon(entry.tag) : null;
  return (
    <span className={free ? "line-chip is-free" : "line-chip"} contentEditable={false} suppressContentEditableWarning data-raw={raw} data-kind={entry?.kind ?? "free"} data-chain={chain} data-scena-tooltip={hover} style={chipColors(entry?.colorKey ?? "neutral")}>
      {icon ? (
        <span className="line-chip-icon" aria-hidden="true">
          {icon}
        </span>
      ) : null}
      {label}
    </span>
  );
}

/** One tag of the line text as a non-editable chip. The raw tag stays the only source of truth: the chip only draws it. */
export function ExpressionChip({ raw, entry, reason, chain }: ChipItem & { chain?: "start" | "end" }) {
  const free = isProposedFree({ raw, entry, reason });
  return <ChipBody raw={raw} entry={entry} label={entry ? entry.label : tagOf(raw)} hover={itemHover({ raw, entry, reason })} chain={chain} free={free} />;
}

/** Three or more adjacent tags drawn as one chip, "A B＋n", whose hover lists them all. */
export function CollapsedExpressionChips({ items }: { items: ChipItem[] }) {
  const names = items.map((item) => (item.entry ? item.entry.label : tagOf(item.raw)));
  const label = `${names[0]} ${names[1]}＋${items.length - 2}`;
  return <ChipBody raw={items.map((item) => item.raw).join("")} entry={items[0].entry} label={label} hover={items.map(itemHover).join(TAG_LIST_GAP)} free={items.some(isProposedFree)} />;
}
