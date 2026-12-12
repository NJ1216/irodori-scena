import { useEffect, useRef, useState } from "react";
import type { DialogueLine } from "../../types";

type ContentPatch = Pick<DialogueLine, "text" | "stageDirection" | "pronunciations">;

/** Keeps keystrokes row-local while ProjectEditSession retains the matching save overlay. */
export function useLineContentDraft(line: DialogueLine, onUpdate: (patch: Partial<DialogueLine>) => void, onCommit: (autoRender: boolean) => void) {
  const [draft, setDraft] = useState<ContentPatch>(() => ({ text: line.text, stageDirection: line.stageDirection, pronunciations: line.pronunciations }));
  const dirty = useRef(false);
  // The text and direction last typed here. A line prop that has caught up with them holds nothing the draft lacks, so the draft stops shadowing it.
  const typed = useRef({ text: line.text, stageDirection: line.stageDirection });
  const lineId = useRef(line.id);
  // A commit ends the dirty state without any prop changing; bumping this re-runs the sync below so a line that changed behind a dirty draft (a split) is taken over.
  const [syncedAt, setSyncedAt] = useState(0);

  useEffect(() => {
    if (lineId.current !== line.id) {
      lineId.current = line.id;
      dirty.current = false;
    }
    if (dirty.current && line.text === typed.current.text && line.stageDirection === typed.current.stageDirection) dirty.current = false;
    if (!dirty.current) setDraft({ text: line.text, stageDirection: line.stageDirection, pronunciations: line.pronunciations });
  }, [line.id, line.pronunciations, line.stageDirection, line.text, syncedAt]);

  const update = (patch: Partial<ContentPatch>) => {
    dirty.current = true;
    typed.current = { ...typed.current, text: patch.text ?? typed.current.text, stageDirection: patch.stageDirection ?? typed.current.stageDirection };
    setDraft((current) => ({ ...current, ...patch }));
    onUpdate(patch);
  };
  const commit = (autoRender: boolean) => {
    onCommit(autoRender);
    dirty.current = false;
    setSyncedAt((count) => count + 1);
  };
  return { draft, update, commit };
}
