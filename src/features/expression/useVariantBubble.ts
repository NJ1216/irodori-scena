import { useCallback, useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type HTMLAttributes, type KeyboardEvent } from "react";
import type { ExpressionEntry } from "./expressionCatalog";
import { clamp } from "../shared/number";

export const VARIANT_OPEN_DELAY_MS = 300;
export const VARIANT_CLOSE_GRACE_MS = 200;

/** Marks the bubble's root so containment checks can treat the portal as part of the palette. */
export const VARIANT_BUBBLE_ATTRIBUTE = "data-variant-bubble";

/** True when the node is the variant bubble or inside it (the bubble is a portal, so the palette's DOM does not contain it). */
export const isInsideVariantBubble = (node: EventTarget | null): boolean => node instanceof Element && node.closest(`[${VARIANT_BUBBLE_ATTRIBUTE}]`) !== null;

type Shown = { tag: string; anchor: HTMLElement };
type TimerName = "open" | "close";

/**
 * State of the "variant bubble": at most one bubble, opened by hovering (after a delay) or focusing an item that has variants,
 * and closed after a short grace so the pointer can cross the gap to the bubble.
 */
export function useVariantBubble() {
  const bubbleId = useId();
  const [shown, setShown] = useState<Shown | null>(null);
  const current = useRef<Shown | null>(null);
  const timers = useRef<Partial<Record<TimerName, number>>>({});
  const refocusing = useRef(false);

  const show = useCallback((next: Shown | null) => {
    current.current = next;
    setShown(next);
  }, []);
  const clearTimer = useCallback((name: TimerName) => {
    window.clearTimeout(timers.current[name]);
    timers.current[name] = undefined;
  }, []);
  const close = useCallback(() => {
    clearTimer("open");
    clearTimer("close");
    show(null);
  }, [clearTimer, show]);
  const startClose = useCallback(() => {
    if (!current.current || timers.current.close !== undefined) return;
    timers.current.close = window.setTimeout(() => {
      timers.current.close = undefined;
      show(null);
    }, VARIANT_CLOSE_GRACE_MS);
  }, [show]);

  useEffect(
    () => () => {
      window.clearTimeout(timers.current.open);
      window.clearTimeout(timers.current.close);
    },
    [],
  );

  /** Esc closes from anywhere; when focus was inside the bubble it returns to the item. */
  useEffect(() => {
    if (!shown) return;
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (isInsideVariantBubble(document.activeElement)) {
        refocusing.current = true;
        shown.anchor.focus();
        refocusing.current = false;
      }
      close();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [shown, close]);

  const focusBubbleChip = (index: number) => {
    const chips = [...(document.getElementById(bubbleId)?.querySelectorAll<HTMLElement>("button") ?? [])];
    chips[clamp(index, 0, chips.length - 1)]?.focus();
  };

  const itemProps = (entry: ExpressionEntry): Partial<ButtonHTMLAttributes<HTMLButtonElement>> => {
    if (!entry.variants?.length) return {};
    const expanded = shown?.tag === entry.tag;
    return {
      "aria-haspopup": "true",
      "aria-expanded": expanded,
      "aria-controls": expanded ? bubbleId : undefined,
      onPointerEnter: (event) => {
        if (current.current?.tag === entry.tag) return clearTimer("close");
        const anchor = event.currentTarget;
        clearTimer("open");
        timers.current.open = window.setTimeout(() => {
          timers.current.open = undefined;
          clearTimer("close");
          show({ tag: entry.tag, anchor });
        }, VARIANT_OPEN_DELAY_MS);
      },
      onPointerLeave: () => {
        clearTimer("open");
        startClose();
      },
      onFocus: (event) => {
        if (refocusing.current) return;
        clearTimer("open");
        clearTimer("close");
        show({ tag: entry.tag, anchor: event.currentTarget });
      },
      onBlur: (event) => {
        if (!isInsideVariantBubble(event.relatedTarget)) close();
      },
      onPointerDownCapture: close,
      onKeyDown: (event) => {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          if (expanded) focusBubbleChip(0);
          else show({ tag: entry.tag, anchor: event.currentTarget });
        } else if (event.key === "Enter" || event.key === " ") close();
      },
    };
  };

  const bubbleProps: HTMLAttributes<HTMLDivElement> = {
    onPointerEnter: () => clearTimer("close"),
    onPointerLeave: startClose,
    onClick: close,
    onBlur: (event) => {
      if (!isInsideVariantBubble(event.relatedTarget) && event.relatedTarget !== shown?.anchor) close();
    },
    onKeyDown: (event: KeyboardEvent<HTMLDivElement>) => {
      const chips = [...event.currentTarget.querySelectorAll<HTMLElement>("button")];
      const index = chips.indexOf(document.activeElement as HTMLElement);
      if (event.key === "ArrowUp") shown?.anchor.focus();
      else if (event.key === "ArrowDown" || event.key === "ArrowRight") focusBubbleChip(index + 1);
      else if (event.key === "ArrowLeft") focusBubbleChip(index - 1);
      else return;
      event.preventDefault();
    },
  };

  return { openTag: shown?.tag ?? null, anchor: shown?.anchor ?? null, bubbleId, itemProps, bubbleProps, close };
}
