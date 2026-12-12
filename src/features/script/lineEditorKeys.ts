import type { KeyboardEvent as ReactKeyboardEvent, RefObject } from "react";
import { primaryModifier } from "../shared/platform";
import { chipDeletionRange } from "./chipDeletion";

type KeyActions = {
  composing: RefObject<boolean>;
  deleteRange: (start: number, end: number, caretBefore: number) => void;
  restoreLocalHistory: (direction: "undo" | "redo") => void;
  ruby: { clearSelection: () => void; setPopover: (value: null) => void; openKeyboardSelection: () => void };
};

function commitsLineOnEnter(event: ReactKeyboardEvent<HTMLDivElement>, composing: boolean) {
  return event.key === "Enter" && !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey && !composing && !event.nativeEvent.isComposing && event.nativeEvent.keyCode !== 229;
}

const isPlainKey = (event: ReactKeyboardEvent<HTMLDivElement>, composing: boolean) => !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey && !composing && !event.nativeEvent.isComposing && event.nativeEvent.keyCode !== 229;

/** Removes the whole chip next to the caret as one history step; false leaves the key to the browser. */
function deleteAdjacentChip(event: ReactKeyboardEvent<HTMLDivElement>, { composing, deleteRange, ruby }: KeyActions) {
  if ((event.key !== "Backspace" && event.key !== "Delete") || !isPlainKey(event, composing.current)) return false;
  const removal = chipDeletionRange(event.currentTarget, event.key);
  if (!removal) return false;
  event.preventDefault();
  ruby.setPopover(null);
  deleteRange(removal.start, removal.end, removal.caret);
  return true;
}

/** Line editor shortcuts: Enter commits the line, Backspace/Delete remove a chip whole, mod+Z undoes inside the line, mod+R opens the ruby action. */
export function handleLineEditorKey(event: ReactKeyboardEvent<HTMLDivElement>, actions: KeyActions) {
  const { composing, restoreLocalHistory, ruby } = actions;
  if (commitsLineOnEnter(event, composing.current)) {
    event.preventDefault();
    event.currentTarget.blur();
    return;
  }
  if (deleteAdjacentChip(event, actions)) return;
  if (primaryModifier(event) && !event.altKey && event.code === "KeyZ" && !composing.current) {
    event.preventDefault();
    ruby.clearSelection();
    ruby.setPopover(null);
    restoreLocalHistory(event.shiftKey ? "redo" : "undo");
    return;
  }
  if (primaryModifier(event) && !event.altKey && !event.shiftKey && event.code === "KeyR") {
    event.preventDefault();
    ruby.openKeyboardSelection();
  }
}
