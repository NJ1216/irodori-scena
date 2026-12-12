/** DOM helpers for the expression chips rendered inside the line editor. A chip (or a hidden scope marker) is a non-editable element that carries its raw text in data-raw. */

export const isChipElement = (node: Node): node is HTMLElement => node instanceof HTMLElement && node.hasAttribute("data-raw");

/** True for text inside a ruby reading (`<rt>`), which is not part of the line's own text. */
export const isReadingNode = (node: Node): boolean => node.parentElement?.closest("rt") !== null;

/** The raw text a chip stands for (one tag, or the joined tags of a collapsed chain). */
export const chipRaw = (node: Node): string => (node instanceof HTMLElement ? (node.getAttribute("data-raw") ?? "") : "");

/** The length of a chip's raw text in code points, the unit of every editor offset. */
export const chipRawLength = (node: Node): number => Array.from(chipRaw(node)).length;
