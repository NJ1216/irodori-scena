import type { AnnotationSpan, ScopeRange } from "../expression/parseAnnotations";

export type TagSpan = Extract<AnnotationSpan, { kind: "tag" }>;
export type Segment = { kind: "text" | "foreign" | "marker" | "invalid"; start: number; end: number; side?: "open" | "close" } | { kind: "chips"; tags: TagSpan[] };
/** A drawn piece with the scopes it sits inside, outermost (opened first) first. */
export type Atom = { segment: Segment; scopes: ScopeRange[] };

const edges = (segment: Segment) => (segment.kind === "chips" ? { start: segment.tags[0].start, end: segment.tags[segment.tags.length - 1].end } : segment);

/** A bracket that looks like a tag but is not one: it holds a non-ASCII letter ([ソフト]). Only flagged, never changed. */
const BRACKETED = /\[[^[\]\n]*\]/g;
const NON_ASCII_LETTER = /(?![\x00-\x7f])\p{L}/u;

type Piece = { kind: "text" | "invalid" | "foreign"; start: number; end: number };

/** Appends a piece, joining it to a directly preceding piece of the same kind (invalid brackets stay separate). */
function pushPiece(segments: Segment[], piece: Piece) {
  const last = segments[segments.length - 1];
  if (last && last.kind === piece.kind && piece.kind !== "invalid" && "end" in last && last.end === piece.start) last.end = piece.end;
  else segments.push(piece);
}

function plainPieces(span: { start: number; end: number }, text: string): Piece[] {
  const pieces: Piece[] = [];
  let from = span.start;
  for (const match of text.slice(span.start, span.end).matchAll(BRACKETED)) {
    if (!NON_ASCII_LETTER.test(match[0])) continue;
    const start = span.start + match.index;
    if (start > from) pieces.push({ kind: "text", start: from, end: start });
    pieces.push({ kind: "invalid", start, end: start + match[0].length });
    from = start + match[0].length;
  }
  if (from < span.end) pieces.push({ kind: "text", start: from, end: span.end });
  return pieces;
}

/** Merges spans into what is drawn: runs of plain text (with invalid-looking brackets flagged when `flagIn` is the line text), dimmed foreign annotations, scope markers, and runs of adjacent tags (a chain). */
export function segmentsOf(spans: AnnotationSpan[], flagIn?: string): Segment[] {
  const segments: Segment[] = [];
  for (const span of spans) {
    const last = segments[segments.length - 1];
    if (span.kind === "tag") {
      if (last?.kind === "chips" && last.tags[last.tags.length - 1].end === span.start) last.tags.push(span);
      else segments.push({ kind: "chips", tags: [span] });
      continue;
    }
    if (span.kind === "scopeOpen" || span.kind === "scopeClose") {
      segments.push({ kind: "marker", start: span.start, end: span.end, side: span.kind === "scopeOpen" ? "open" : "close" });
      continue;
    }
    if (span.kind === "text" && flagIn !== undefined) plainPieces(span, flagIn).forEach((piece) => pushPiece(segments, piece));
    else pushPiece(segments, { kind: span.kind === "foreign" ? "foreign" : "text", start: span.start, end: span.end });
  }
  return segments;
}

/** Attaches to every piece the scopes enclosing it. A scope's own markers sit outside it; an unclosed scope encloses everything after its opening marker. */
export function atomsOf(segments: Segment[], ranges: ScopeRange[]): Atom[] {
  return segments.map((segment) => {
    const { start, end } = edges(segment);
    return { segment, scopes: ranges.filter((range) => range.innerStart <= start && end <= range.innerEnd) };
  });
}
