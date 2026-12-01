export type ReleaseHeading = { group: string; text: string };

const CHANGE_SECTION = /^###\s+.*からの変更\s*$/;
const EMOJI = /[\p{Extended_Pictographic}\u{200d}\u{fe0f}]+/gu;

function cleanInline(raw: string): string {
  return raw
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/(\*\*|__|\*|_)(.+?)\1/g, "$2")
    .replace(EMOJI, "")
    .replace(/\s+/g, " ")
    .trim();
}

function firstSentence(text: string): string {
  const end = text.indexOf("。");
  return end === -1 ? text : text.slice(0, end + 1);
}

export function extractReleaseHeadings(body: string, limit = 4): { headings: ReleaseHeading[]; remaining: number } {
  const all: ReleaseHeading[] = [];
  let inSection = false;
  let group = "";
  for (const line of body.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!inSection) {
      inSection = CHANGE_SECTION.test(trimmed);
      continue;
    }
    if (/^#{1,3}\s/.test(trimmed)) break;
    const groupMatch = /^####\s+(.*)$/.exec(trimmed);
    if (groupMatch) {
      group = cleanInline(groupMatch[1]);
      continue;
    }
    const bullet = /^[-*]\s+(.*)$/.exec(trimmed);
    if (!bullet) continue;
    const text = firstSentence(cleanInline(bullet[1]));
    if (text) all.push({ group, text });
  }
  return {
    headings: all.slice(0, limit),
    remaining: Math.max(0, all.length - limit),
  };
}
