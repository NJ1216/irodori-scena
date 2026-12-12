import { describe, expect, it } from "vitest";
import { placeBesideAnchor, type AnchorRect } from "./viewportPosition";

const GAP = 4;
const MARGIN = 8;

// The two implementations this helper replaced (BaseDeliveryPicker.place and VariantBubble.place), kept as references.
function legacyBelowStart(a: AnchorRect, width: number, height: number) {
  const below = window.innerHeight - a.bottom - GAP - MARGIN;
  const above = a.top - GAP - MARGIN;
  const useBelow = height <= below || below >= above;
  const maxHeight = Math.max(0, useBelow ? below : above);
  const used = Math.min(height, maxHeight);
  return { left: Math.max(MARGIN, Math.min(a.left, window.innerWidth - width - MARGIN)), top: useBelow ? a.bottom + GAP : a.top - GAP - used, maxHeight };
}
function legacyAboveCenter(a: AnchorRect, width: number, height: number) {
  const above = a.top - GAP - MARGIN;
  const below = window.innerHeight - a.bottom - GAP - MARGIN;
  const useAbove = height <= above || (height > below && above >= below);
  const maxHeight = Math.max(0, useAbove ? above : below);
  const used = Math.min(height, maxHeight);
  return { left: Math.max(MARGIN, Math.min(a.left + a.width / 2 - width / 2, window.innerWidth - width - MARGIN)), top: useAbove ? a.top - GAP - used : a.bottom + GAP, maxHeight };
}

describe("placeBesideAnchor", () => {
  const below = { prefer: "below", align: "start", gap: GAP, margin: MARGIN } as const;
  const above = { prefer: "above", align: "center", gap: GAP, margin: MARGIN } as const;

  it("sits below a start-aligned anchor when it fits", () => {
    const anchor = { left: 100, top: 100, bottom: 120, width: 40 };
    expect(placeBesideAnchor(anchor, { width: 200, height: 150 }, below)).toEqual({ left: 100, top: 124, maxHeight: window.innerHeight - 120 - GAP - MARGIN });
  });

  it("flips above when there is no room below and more above, ending at the anchor top minus the gap", () => {
    const anchor = { left: 50, top: window.innerHeight - 60, bottom: window.innerHeight - 40, width: 40 };
    const result = placeBesideAnchor(anchor, { width: 100, height: 120 }, below);
    expect(result.top + 120).toBe(anchor.top - GAP);
    expect(result.maxHeight).toBe(anchor.top - GAP - MARGIN);
  });

  it("centres above its anchor and flips below near the top of the window", () => {
    const centred = placeBesideAnchor({ left: 300, top: 400, bottom: 420, width: 60 }, { width: 100, height: 80 }, above);
    expect(centred).toMatchObject({ left: 280, top: 400 - GAP - 80 });
    const flipped = placeBesideAnchor({ left: 300, top: 20, bottom: 40, width: 60 }, { width: 100, height: 80 }, above);
    expect(flipped.top).toBe(40 + GAP);
  });

  it("keeps the box inside the window and shrinks it to the room available", () => {
    const edge = placeBesideAnchor({ left: window.innerWidth - 10, top: 300, bottom: 320, width: 10 }, { width: 200, height: 40 }, below);
    expect(edge.left).toBe(window.innerWidth - 200 - MARGIN);
    const tall = placeBesideAnchor({ left: 0, top: 10, bottom: 30, width: 10 }, { width: 50, height: 5000 }, below);
    expect(tall.left).toBe(MARGIN);
    expect(tall.maxHeight).toBe(window.innerHeight - 30 - GAP - MARGIN);
  });

  it("matches both replaced implementations over a grid of anchors and box sizes", () => {
    const tops = [-20, 5, 40, 200, 380, window.innerHeight - 40, window.innerHeight + 10];
    const lefts = [-30, 0, 12, 400, window.innerWidth - 20, window.innerWidth + 30];
    for (const top of tops) {
      for (const left of lefts) {
        for (const height of [10, 90, 300, 700, 3000]) {
          for (const width of [30, 160, 420]) {
            const anchor = { left, top, bottom: top + 22, width: 48 };
            expect(placeBesideAnchor(anchor, { width, height }, below)).toEqual(legacyBelowStart(anchor, width, height));
            expect(placeBesideAnchor(anchor, { width, height }, above)).toEqual(legacyAboveCenter(anchor, width, height));
          }
        }
      }
    }
  });
});
