import { useEffect, useState, type RefObject } from "react";
import { createPortal } from "react-dom";
import type { ExpressionEntry } from "../expression/expressionCatalog";
import { ExpressionTagPalette } from "../expression/ExpressionTagPalette";
import { insertTagText, wrapScope } from "../expression/expressionInsert";
import { EXPRESSION_TEXTS } from "../expression/expressionTexts";
import { EmojiPalette } from "../script/EmojiPalette";
import { Toast } from "../shared/Toast";
import { useModelCapabilities } from "../shared/useModelCapabilities";
import { insertTextAtSelection } from "./characterViewModelHelpers";
import { revealVoiceSampleEmojis } from "./voiceSampleEmojiVisibility";

const REFUSAL_TOAST_MS = 3_000;

/** Wraps the textarea's selection (an empty pair at the caret when nothing is selected); false when the same scope would nest. */
function wrapSelection(input: HTMLTextAreaElement, scope: string, onText: (next: string) => void): boolean {
  const result = wrapScope(input.value, input.selectionStart, input.selectionEnd, scope);
  if ("refused" in result) return false;
  onText(result.text);
  window.requestAnimationFrame(() => {
    input.focus();
    input.setSelectionRange(result.selStart, result.selEnd);
  });
  return true;
}

export function VoiceSampleInserter({ input, onText }: { input: RefObject<HTMLTextAreaElement | null>; onText: (next: string) => void }) {
  const { expressionControl } = useModelCapabilities();
  const [refused, setRefused] = useState(false);
  useEffect(() => {
    if (!refused) return;
    const timer = window.setTimeout(() => setRefused(false), REFUSAL_TOAST_MS);
    return () => window.clearTimeout(timer);
  }, [refused]);
  const insertEntry = (entry: ExpressionEntry) => {
    const target = input.current;
    if (!target) return;
    if (entry.kind !== "scope") return insertTextAtSelection(target, insertTagText(entry.tag), onText);
    if (!wrapSelection(target, entry.tag, onText)) setRefused(true);
  };
  const tags = expressionControl === "tags";
  return (
    <details className="voice-sample-emoji-inserter" onToggle={(event) => revealVoiceSampleEmojis(event.currentTarget)}>
      <summary>{tags ? "表情タグを挿入" : "表情EMOJIを挿入"}</summary>
      {tags ? <ExpressionTagPalette onInsert={insertEntry} onRefused={() => setRefused(true)} /> : <EmojiPalette onInsert={(emoji) => insertTextAtSelection(input.current, emoji, onText)} />}
      {refused && createPortal(<Toast title={EXPRESSION_TEXTS.refusal} />, document.body)}
    </details>
  );
}
