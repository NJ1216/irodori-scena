/** A 600 x 100 box at the given top edge, as getBoundingClientRect would report it. */
export function rect(top: number): DOMRect {
  return { x: 20, y: top, left: 20, top, right: 620, bottom: top + 100, width: 600, height: 100, toJSON: () => ({}) } as DOMRect;
}
