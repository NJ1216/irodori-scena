import { useEffect } from "react";
import type { ProjectEditSession } from "../studio/projectEditSession";
import { discardDictionaryRun } from "./dictionarySuggestionRun";
import { clearCachedDictionaryEntries } from "./usePronunciationDictionary";

/**
 * Studio-level: opening, closing or replacing the project drops the 読みを推測 run and the cached dictionary, so
 * neither its result nor the old project's entries reach the new project. The server call itself cannot be stopped.
 */
export function useDiscardDictionaryRunOnReplace(editSession: Pick<ProjectEditSession, "onReplace">) {
  useEffect(
    () =>
      editSession.onReplace(() => {
        discardDictionaryRun();
        clearCachedDictionaryEntries();
      }),
    [editSession],
  );
}
