import type { CSSProperties, ReactNode } from "react";
import { TAG_LIST_GAP } from "../expression/deliveryVocabulary";
import { EXPRESSION_ENTRIES } from "../expression/expressionCatalog";

const SCOPE_ENTRIES = new Map(EXPRESSION_ENTRIES.filter((entry) => entry.kind === "scope").map((entry) => [entry.tag, entry]));

/** The text of one scope drawn (its hover lists every scope enclosing it, outermost first) as a pale band under its lower third, with the scope's text style. The band only draws: the raw markers stay the source of truth. */
export function ScopeBand({ scope, enclosing = [scope], children }: { scope: string; enclosing?: string[]; children: ReactNode }) {
  const entry = SCOPE_ENTRIES.get(scope);
  const hover = Array.from(new Set(enclosing))
    .map((name) => {
      const known = SCOPE_ENTRIES.get(name);
      return known ? `${known.label}  ${known.tag}` : name;
    })
    .join(TAG_LIST_GAP);
  const style = { "--scope-band": `var(--scena-expression-${entry?.colorKey ?? "neutral"}-bg)` } as CSSProperties;
  return (
    <span className="scope-band" data-scope={scope} data-scena-tooltip={hover} style={style}>
      {children}
    </span>
  );
}

/** A zero-width space gives the marker real (empty-looking) content: an empty non-editable span makes Chrome apply an IME commit next to it twice. The editor never reads it (the raw text is data-raw). */
const ZERO_WIDTH_SPACE = String.fromCharCode(0x200b);

/** An opening or closing scope marker: invisible, zero width, and one unit for editing (Backspace removes the whole marker). */
export function ScopeMarker({ raw, side }: { raw: string; side: "open" | "close" }) {
  return (
    <span className="scope-marker" contentEditable={false} suppressContentEditableWarning data-raw={raw} data-side={side}>
      {ZERO_WIDTH_SPACE}
    </span>
  );
}
