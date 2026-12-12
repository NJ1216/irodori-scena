import { useLayoutEffect, useRef, useState, type CSSProperties, type HTMLAttributes, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { ExpressionEntry } from "./expressionCatalog";
import { EXPRESSION_TEXTS } from "./expressionTexts";
import { VARIANT_BUBBLE_ATTRIBUTE } from "./useVariantBubble";
import { measureBox, placeBesideAnchor, type BoxPlacement } from "../shared/viewportPosition";

const VIEWPORT_MARGIN = 8;
const ANCHOR_GAP = 4;

/** Above the item (the palette is bottom-anchored), flipped below when there is no room, clamped inside the viewport, never over the item. */
function place(anchor: HTMLElement, bubble: HTMLElement): BoxPlacement {
  return placeBesideAnchor(anchor.getBoundingClientRect(), measureBox(bubble), { prefer: "above", align: "center", gap: ANCHOR_GAP, margin: VIEWPORT_MARGIN });
}

type Props = { entry: ExpressionEntry; anchor: HTMLElement; id: string; children: ReactNode; onAnchorGone?: () => void } & HTMLAttributes<HTMLDivElement>;

/** The named overlay interaction "variant bubble": the finer deliveries of one item. It never moves or resizes anything in the palette. */
export function VariantBubble({ entry, anchor, id, children, onAnchorGone, style, ...rest }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const [placement, setPlacement] = useState<BoxPlacement | null>(null);

  useLayoutEffect(() => {
    const bubble = root.current;
    if (!bubble) return;
    const update = () => {
      if (!anchor.isConnected) return onAnchorGone?.();
      setPlacement(place(anchor, bubble));
    };
    // The palette closing hides the item (display: none), which gives it no box.
    const closeWhenHidden = () => (anchor.getClientRects().length === 0 ? onAnchorGone?.() : update());
    update();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(closeWhenHidden);
    observer?.observe(anchor);
    return () => {
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
      observer?.disconnect();
    };
  }, [anchor, onAnchorGone]);

  const positioned: CSSProperties = placement ? { left: placement.left, top: placement.top, maxHeight: placement.maxHeight } : { visibility: "hidden" };
  return createPortal(
    <div {...rest} ref={root} id={id} role="group" aria-label={EXPRESSION_TEXTS.variantsOf(entry.label)} className="expression-variant-bubble" {...{ [VARIANT_BUBBLE_ATTRIBUTE]: "" }} style={{ ...positioned, ...style }}>
      {children}
    </div>,
    document.body,
  );
}
