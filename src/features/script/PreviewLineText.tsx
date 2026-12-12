import { useMemo } from "react";
import { AnnotatedText } from "./AnnotatedText";

const noRuby = () => {};

/**
 * A proposed or original line in the script assistant preview: tags as read-only chips, scopes as bands.
 * A free tag of the proposal carries its reason, unless the original line already had that same tag (the author's own stays plain).
 */
export function PreviewLineText({ text, freeTags = [], originalText = "" }: { text: string; freeTags?: Array<{ tag: string; reason: string }>; originalText?: string }) {
  const reasons = useMemo(() => new Map(freeTags.filter((item) => !originalText.includes(`[${item.tag}]`)).map((item) => [item.tag, item.reason])), [freeTags, originalText]);
  return <AnnotatedText text={text} values={[]} expressionControl="tags" onEditRuby={noRuby} freeTagReasons={reasons} />;
}
