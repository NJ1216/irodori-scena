import { FREE_TAG_PATTERN, SCOPE_TAGS, TAG_ENTRIES, type VocabularyEntry } from "./expressionCatalog";

export type AnnotationSpan = { kind: "text"; start: number; end: number } | { kind: "tag"; start: number; end: number; tag: string; entry?: VocabularyEntry; valid: boolean } | { kind: "scopeOpen" | "scopeClose"; start: number; end: number; scope: string } | { kind: "foreign"; start: number; end: number };

export type ScopeRange = { scope: string; open: number; close: number | null; innerStart: number; innerEnd: number };

const SCOPE_MARKER = new RegExp(`^<(/?)(${SCOPE_TAGS.join("|")})>`);
const TAG_MARKER = /^\[([^[\]]*)\]/;

/** Mirrors is_emoji_component in server/modules/llm_emoji_policy.py (U+1F000-1FAFF, U+2300-2BFF, ZWJ U+200D, VS15/VS16 U+FE0E/FE0F). */
function isEmojiComponent(codePoint: number): boolean {
  return (codePoint >= 0x1f000 && codePoint <= 0x1faff) || (codePoint >= 0x2300 && codePoint <= 0x2bff) || codePoint === 0x200d || codePoint === 0xfe0e || codePoint === 0xfe0f;
}

/** Length in UTF-16 units of the emoji run starting at index, or 0. */
function emojiRunLength(text: string, index: number): number {
  let cursor = index;
  while (cursor < text.length) {
    const codePoint = text.codePointAt(cursor) as number;
    if (!isEmojiComponent(codePoint)) break;
    cursor += codePoint > 0xffff ? 2 : 1;
  }
  return cursor - index;
}

/** Splits raw line text into spans that tile it exactly. Offsets are UTF-16 indices. */
export function parseAnnotations(text: string, expressionControl: "emoji" | "tags"): AnnotationSpan[] {
  const spans: AnnotationSpan[] = [];
  const tagsMode = expressionControl === "tags";
  const push = (span: AnnotationSpan) => {
    const last = spans[spans.length - 1];
    if (span.kind === "text" && last?.kind === "text" && last.end === span.start) last.end = span.end;
    else if (span.kind === "foreign" && last?.kind === "foreign" && last.end === span.start) last.end = span.end;
    else spans.push(span);
  };
  let index = 0;
  while (index < text.length) {
    const rest = text.slice(index);
    const scope = rest.startsWith("<") ? SCOPE_MARKER.exec(rest) : null;
    if (scope) {
      const end = index + scope[0].length;
      push(tagsMode ? { kind: scope[1] ? "scopeClose" : "scopeOpen", start: index, end, scope: scope[2] } : { kind: "foreign", start: index, end });
      index = end;
      continue;
    }
    const tag = rest.startsWith("[") ? TAG_MARKER.exec(rest) : null;
    if (tag && FREE_TAG_PATTERN.test(tag[1])) {
      const end = index + tag[0].length;
      push(tagsMode ? { kind: "tag", start: index, end, tag: tag[1], entry: TAG_ENTRIES.get(tag[1]), valid: true } : { kind: "foreign", start: index, end });
      index = end;
      continue;
    }
    const emoji = tagsMode ? emojiRunLength(text, index) : 0;
    if (emoji > 0) {
      push({ kind: "foreign", start: index, end: index + emoji });
      index += emoji;
      continue;
    }
    const step = (text.codePointAt(index) as number) > 0xffff ? 2 : 1;
    push({ kind: "text", start: index, end: index + step });
    index += step;
  }
  return spans;
}

/** Pairs scope markers by stack per scope name; an unclosed open runs to the end, a stray close is ignored. */
export function scopeRanges(spans: AnnotationSpan[], textLength: number): ScopeRange[] {
  const ranges: ScopeRange[] = [];
  const stacks = new Map<string, ScopeRange[]>();
  for (const span of spans) {
    if (span.kind === "scopeOpen") {
      const range: ScopeRange = { scope: span.scope, open: span.start, close: null, innerStart: span.end, innerEnd: textLength };
      ranges.push(range);
      stacks.set(span.scope, [...(stacks.get(span.scope) ?? []), range]);
    } else if (span.kind === "scopeClose") {
      const range = stacks.get(span.scope)?.pop();
      if (range) {
        range.close = span.start;
        range.innerEnd = span.start;
      }
    }
  }
  return ranges;
}
