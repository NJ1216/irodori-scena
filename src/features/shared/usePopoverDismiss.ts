import { useEffect, useRef, type RefObject } from "react";

/** A part of the page that counts as "inside" the popover: a ref, an element, or a selector matched against the pointer target's ancestors. */
export type PopoverRegion = RefObject<Element | null> | Element | string | null | undefined;

function contains(region: PopoverRegion, target: EventTarget | null): boolean {
  if (!region) return false;
  if (typeof region === "string") return target instanceof Element && target.closest(region) !== null;
  const element = "current" in region ? region.current : region;
  return Boolean(element?.contains(target as Node));
}

/**
 * Closes a popover or menu when the pointer goes down outside every region (and, with `escape`, on Escape).
 * The latest `onClose` and regions are used without re-registering the document listeners.
 */
export function usePopoverDismiss(onClose: () => void, regions: readonly PopoverRegion[], { enabled = true, escape = false }: { enabled?: boolean; escape?: boolean } = {}) {
  const latest = useRef({ onClose, regions });
  useEffect(() => {
    latest.current = { onClose, regions };
  });
  useEffect(() => {
    if (!enabled) return;
    const away = (event: PointerEvent) => {
      if (!latest.current.regions.some((region) => contains(region, event.target))) latest.current.onClose();
    };
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") latest.current.onClose();
    };
    document.addEventListener("pointerdown", away);
    if (escape) document.addEventListener("keydown", onEscape);
    return () => {
      document.removeEventListener("pointerdown", away);
      if (escape) document.removeEventListener("keydown", onEscape);
    };
  }, [enabled, escape]);
}
