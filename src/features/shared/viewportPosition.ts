import { clamp } from "./number";

export type AnchorRect = { left: number; top: number; bottom: number; width: number };
export type BoxPlacement = { left: number; top: number; maxHeight: number };

/** The box's width and its full content height (scroll height plus its own border), the size a placement must fit. */
export function measureBox(element: HTMLElement): { width: number; height: number } {
  return { width: element.offsetWidth, height: element.scrollHeight + (element.offsetHeight - element.clientHeight) };
}

/**
 * Places a box beside an anchor: on the preferred side when it fits or has at least as much room, otherwise on the other side,
 * shrinking to the room available. Horizontally it is aligned to the anchor's start or centre and kept inside the window.
 */
export function placeBesideAnchor(anchor: AnchorRect, box: { width: number; height: number }, { prefer, align, gap, margin }: { prefer: "above" | "below"; align: "start" | "center"; gap: number; margin: number }): BoxPlacement {
  const above = anchor.top - gap - margin;
  const below = window.innerHeight - anchor.bottom - gap - margin;
  const [preferredRoom, otherRoom] = prefer === "above" ? [above, below] : [below, above];
  const onPreferredSide = box.height <= preferredRoom || preferredRoom >= otherRoom;
  const isAbove = onPreferredSide === (prefer === "above");
  const maxHeight = Math.max(0, isAbove ? above : below);
  const used = Math.min(box.height, maxHeight);
  const wantedLeft = align === "center" ? anchor.left + anchor.width / 2 - box.width / 2 : anchor.left;
  return {
    left: clamp(wantedLeft, margin, window.innerWidth - box.width - margin),
    top: isAbove ? anchor.top - gap - used : anchor.bottom + gap,
    maxHeight,
  };
}

/** Top-left corner for a box of `size` wanted at (x, y), kept `margin` pixels inside the window. */
export function clampToViewport(x: number, y: number, size: { width: number; height: number }, margin: number): { left: number; top: number } {
  return { left: clamp(x, margin, window.innerWidth - size.width - margin), top: clamp(y, margin, window.innerHeight - size.height - margin) };
}
