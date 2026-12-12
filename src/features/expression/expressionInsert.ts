import { FREE_TAG_PATTERN, SCOPE_TAGS } from "./expressionCatalog";

export function insertTagText(tag: string): string {
  return `[${tag}]`;
}

// A run of adjacent tags may pass through scope markers: [calm]<whisper>[calm] still holds [calm] twice at one position.
const RUN_UNIT = `(?:\\[[^[\\]\\n]*\\]|</?(?:${SCOPE_TAGS.join("|")})>)`;
const TAG_BEFORE = new RegExp(`${RUN_UNIT}+$`);
const TAG_AFTER = new RegExp(`^${RUN_UNIT}+`);
const SQUARE_TAG = /\[[^[\]\n]*\]/g;
const sameTag = (tag: string) => tag.replace(/\s*,\s*/g, ", ");

/** True when the run of square-bracket tags touching `offset` (UTF-16 index) on either side already holds `tagText`; spaces around commas are ignored. */
export function tagAlreadyAt(text: string, offset: number, tagText: string): boolean {
  const run = (text.slice(0, offset).match(TAG_BEFORE)?.[0] ?? "") + (text.slice(offset).match(TAG_AFTER)?.[0] ?? "");
  const wanted = sameTag(tagText);
  return (run.match(SQUARE_TAG) ?? []).some((tag) => sameTag(tag) === wanted);
}

export type WrapScopeResult = { text: string; selStart: number; selEnd: number } | { refused: "nested-same" };

const isLow = (c: number) => c >= 0xdc00 && c <= 0xdfff;
const isHigh = (c: number) => c >= 0xd800 && c <= 0xdbff;

type Token = { start: number; end: number; scope: string | null; role: "open" | "close" | "free"; partner: number };

const TOKEN_PATTERN = new RegExp(`<(/?)(${SCOPE_TAGS.join("|")})>|\\[${FREE_TAG_PATTERN.source.slice(1, -1)}\\]`, "g");

/** Scope tags and free tags in the text, with each scope tag's matching partner index (-1 when unmatched). */
function tagTokens(text: string): Token[] {
  const tokens: Token[] = [];
  const open: number[] = [];
  for (const match of text.matchAll(TOKEN_PATTERN)) {
    const start = match.index ?? 0;
    const end = start + match[0].length;
    if (!match[2]) {
      tokens.push({ start, end, scope: null, role: "free", partner: -1 });
      continue;
    }
    const index = tokens.length;
    if (!match[1]) {
      tokens.push({ start, end, scope: match[2], role: "open", partner: -1 });
      open.push(index);
      continue;
    }
    tokens.push({ start, end, scope: match[2], role: "close", partner: -1 });
    for (let i = open.length - 1; i >= 0; i -= 1) {
      if (tokens[open[i]].scope !== match[2]) continue;
      tokens[index].partner = open[i];
      tokens[open[i]].partner = index;
      open.splice(i, 1);
      break;
    }
  }
  return tokens;
}

/** Widens [start, end] until no scope pair is cut in half; the range only ever grows. */
function includePartners(tokens: Token[], start: number, end: number): [number, number] {
  let s = start;
  let e = end;
  for (let changed = true; changed;) {
    changed = false;
    for (const token of tokens) {
      if (token.partner < 0 || token.start < s || token.end > e) continue;
      const partner = tokens[token.partner];
      if (partner.start >= s && partner.end <= e) continue;
      s = Math.min(s, partner.start);
      e = Math.max(e, partner.end);
      changed = true;
    }
  }
  return [s, e];
}

function conflictsWithSameScope(tokens: Token[], start: number, end: number, scope: string): boolean {
  return tokens.some((token) => {
    if (token.scope !== scope) return false;
    if (token.start >= start && token.end <= end) return true;
    if (token.role !== "open" || token.partner < 0) return false;
    return token.end <= start && end <= tokens[token.partner].start;
  });
}

/** Moves a boundary that falls inside a tag to the tag's edge (a caret goes after the tag). */
function snapToTags(tokens: Token[], start: number, end: number, collapsed: boolean): [number, number] {
  let s = start;
  let e = end;
  for (const token of tokens) {
    if (s > token.start && s < token.end) s = collapsed ? token.end : token.start;
    if (!collapsed && e > token.start && e < token.end) e = token.end;
  }
  return [s, collapsed ? s : e];
}

function clampRange(text: string, start: number, end: number): [number, number] {
  let s = Math.max(0, Math.min(start, end, text.length));
  let e = Math.min(text.length, Math.max(start, end));
  if (s > 0 && isLow(text.charCodeAt(s)) && isHigh(text.charCodeAt(s - 1))) s -= 1;
  if (start === end) e = s;
  else if (e > 0 && e < text.length && isLow(text.charCodeAt(e)) && isHigh(text.charCodeAt(e - 1))) e += 1;
  return [s, e];
}

/**
 * Wraps text[start:end] in <scope>…</scope>; offsets are UTF-16 indices.
 * A boundary inside a tag moves outward to the tag's edge (a caret moves after it), and the range widens to keep every existing scope pair whole.
 */
export function wrapScope(text: string, start: number, end: number, scope: string): WrapScopeResult {
  const collapsed = start === end;
  const tokens = tagTokens(text);
  const [clampedStart, clampedEnd] = clampRange(text, start, end);
  let [s, e] = snapToTags(tokens, clampedStart, clampedEnd, collapsed);
  if (!collapsed) [s, e] = includePartners(tokens, s, e);
  if (conflictsWithSameScope(tokens, s, e, scope)) return { refused: "nested-same" };
  const open = `<${scope}>`;
  const close = `</${scope}>`;
  return {
    text: text.slice(0, s) + open + text.slice(s, e) + close + text.slice(e),
    selStart: s + open.length,
    selEnd: e + open.length,
  };
}
