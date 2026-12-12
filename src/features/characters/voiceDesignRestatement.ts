import type { VoiceDesign } from "./voiceDesign";

/** Segment delimiters of a free field (sentence and clause marks, line breaks). */
const DELIMITERS = /([。、，,！？!?\n]+)/u;
const FILLERS = ["声質", "話し方", "です", "声", "の", "な", "で"];

/** The option words a form currently has selected (age, gender, pitch, style, each quality), longest first. */
export function selectedOptionWords(design: Pick<VoiceDesign, "age" | "gender" | "pitch" | "qualities" | "style">): string[] {
  const words = [design.age, design.gender, design.pitch, design.style, ...design.qualities].filter((word): word is string => Boolean(word));
  return [...new Set(words)].sort((a, b) => b.length - a.length);
}

const isOnlySelectedWords = (segment: string, words: readonly string[]) => {
  let rest = segment;
  for (const word of [...words, ...FILLERS]) rest = rest.split(word).join("");
  return rest.replace(/\s+/gu, "") === "";
};

/**
 * Removes the segments of a free field that only restate the final selects. A segment (split at 。、，,！？!? and line
 * breaks) goes when nothing is left after taking out the selected option words and the fillers 声 声質 話し方 の な で です.
 * Paraphrases (低い vs 低め) are not matched, so real content is never dropped. Kept text stays verbatim.
 */
export function removeSelectRestatements(text: string, selected: Pick<VoiceDesign, "age" | "gender" | "pitch" | "qualities" | "style">): string {
  const words = selectedOptionWords(selected);
  if (!words.length) return text;
  const parts = text.split(DELIMITERS); // segment, delimiter, segment, delimiter, ...
  let dropped = false;
  let kept = "";
  for (let index = 0; index < parts.length; index += 2) {
    const segment = parts[index];
    const delimiter = parts[index + 1] ?? "";
    if (segment.trim() && isOnlySelectedWords(segment, words)) {
      dropped = true;
      continue;
    }
    kept += segment + delimiter;
  }
  if (!dropped) return text;
  return kept.replace(/^[\s。、，,！？!?]+/u, "").replace(/[\s、，,]+$/u, "");
}
