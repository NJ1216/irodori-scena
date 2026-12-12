import type { PronunciationDictionaryChangeResult, PronunciationDictionaryEntry } from "../../types";
import type { ChangeDictionary } from "./usePronunciationDictionary";
import { errorMessage } from "../../api-failure";
import { beginDictionaryRun, finishDictionaryRun, isDictionaryRunCurrent, useDictionaryRun, type DictionaryRunKind } from "./dictionarySuggestionRun";

export function useDictionarySuggestions({
  castEntries,
  manualEntries,
  changeDictionary,
  acceptChange,
  onNotice,
}: {
  castEntries: PronunciationDictionaryEntry[];
  manualEntries: PronunciationDictionaryEntry[];
  changeDictionary: ChangeDictionary;
  acceptChange: (result: PronunciationDictionaryChangeResult) => void;
  onNotice: (message: string) => void;
}) {
  const run = useDictionaryRun();
  const suggest = async (source: PronunciationDictionaryEntry[], operation: "suggest-manual" | "suggest-cast", kind: DictionaryRunKind) => {
    const token = beginDictionaryRun(kind);
    if (token === null) return;
    const blank = new Set(source.filter((entry) => !entry.reading).map((entry) => entry.id));
    try {
      const result = await changeDictionary({ operation });
      // A project change while this ran means the result is not for what is on screen: apply and announce nothing.
      if (!isDictionaryRunCurrent(token)) return;
      acceptChange(result);
      const suggested = result.entries.filter((entry) => blank.has(entry.id) && entry.reading).map((entry) => entry.id);
      finishDictionaryRun(token, { suggestedIds: suggested, affectedLineIds: result.affectedLineIds });
      onNotice(suggested.length ? `${suggested.length}件の読みを推測しました。` : "読み候補を取得できませんでした。");
    } catch (error) {
      if (!isDictionaryRunCurrent(token)) return;
      finishDictionaryRun(token);
      onNotice(`読みを推測できません: ${errorMessage(error)}`);
    }
  };
  return {
    llmBusy: run.kind !== null,
    llmRunKind: run.kind,
    llmStartedAt: run.startedAt,
    llmFinished: run.finished,
    llmSuggestedIds: run.suggestedIds,
    llmLandedIds: run.landedIds,
    suggestManual: () => suggest(manualEntries, "suggest-manual", "manual"),
    suggestCast: () => suggest(castEntries, "suggest-cast", "cast"),
  };
}
