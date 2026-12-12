import { useCallback, useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { api } from "../../api";
import { errorMessage } from "../../api-failure";
import type { ProjectEditSession } from "../studio/projectEditSession";
import type { DraftComposerState } from "../studio/types";
import { useAiLanded, useAiRun } from "../shared/useAiRun";

const THEME_BUSY = "theme-suggestion";
export type ThemeMode = "random" | "detail";
export type ThemePayload = Parameters<typeof api.suggestTheme>[0];

/**
 * The AI台本 theme suggestion run (「おまかせ台本」 / 「アイディアを広げる」). It lives above the draft page, so
 * switching tabs does not abort it and the result lands in the composer the user left. Only the cancel button or a
 * project open/close/replace stops it; neither applies anything or shows a notice.
 */
export function useDraftThemeRun({
  editSession,
  onComposerChange,
  onNotice,
  onBusy,
}: {
  editSession: Pick<ProjectEditSession, "onReplace">;
  onComposerChange: Dispatch<SetStateAction<DraftComposerState>>;
  onNotice: (text: string) => void;
  /** The studio busy setter; the run takes the lock only when it is free and releases only its own key. */
  onBusy: Dispatch<SetStateAction<string | null>>;
}) {
  const run = useAiRun<ThemeMode>();
  const landed = useAiLanded();
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const { cancel } = run;
  useEffect(() => editSession.onReplace(cancel), [editSession, cancel]);
  const start = useCallback(
    async (mode: ThemeMode, payload: ThemePayload) => {
      onBusy((current) => current ?? THEME_BUSY);
      setStartedAt(Date.now());
      try {
        const result = await run.run(mode, (signal) => api.suggestTheme(payload, signal));
        if (result.cancelled) return;
        onComposerChange((current) => ({ ...current, theme: result.value.theme }));
        landed.pulse();
        onNotice("AIのテーマ案を入力欄へ反映しました。必要に応じて整えてください。");
      } catch (error) {
        onNotice(`テーマを提案できませんでした: ${errorMessage(error)}`);
      } finally {
        setStartedAt(null);
        // The run outlives the page, so another feature may hold the lock by now; never clear what is not ours.
        onBusy((current) => (current === THEME_BUSY ? null : current));
      }
    },
    [run, landed, onBusy, onComposerChange, onNotice],
  );
  return { mode: run.runningKey, startedAt, landed: landed.landed, start, onCancel: cancel };
}

export type DraftThemeRun = ReturnType<typeof useDraftThemeRun>;
