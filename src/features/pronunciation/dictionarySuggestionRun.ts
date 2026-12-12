import { useSyncExternalStore } from "react";
import { AI_LANDED_MS } from "../shared/AiActivity";

/**
 * The state of the 読みを推測 run. It lives outside the page, like the dictionary cache, so leaving and returning to
 * the page keeps the cell lock, the elapsed time and the landing highlight. The run cannot be cancelled (it writes to
 * the dictionary on the server); opening, closing or replacing the project only stops the page applying its result.
 */
export type DictionaryRunKind = "cast" | "manual";
export type DictionaryRunState = {
  kind: DictionaryRunKind | null;
  startedAt: number | null;
  /** Entries whose reading the LLM filled in, shown in the AI-suggested colour until the user edits them. */
  suggestedIds: Set<string>;
  /** Entries that just received a reading, highlighted briefly. */
  landedIds: Set<string>;
  /** Counts finished runs, so a page mounted mid-run knows to re-read the cached entries. */
  finished: number;
  /** Lines whose reading changed in a finished run that no page was there to offer a regeneration for. */
  pendingAffectedLineIds: string[];
};

const idle: DictionaryRunState = { kind: null, startedAt: null, suggestedIds: new Set(), landedIds: new Set(), finished: 0, pendingAffectedLineIds: [] };
let state = idle;
let runId = 0;
let landedTimer: number | undefined;
const listeners = new Set<() => void>();

function publish(next: Partial<DictionaryRunState>) {
  state = { ...state, ...next };
  listeners.forEach((listener) => listener());
}

/** Starts a run; returns its token, or null when one is already running. */
export function beginDictionaryRun(kind: DictionaryRunKind): number | null {
  if (state.kind) return null;
  runId += 1;
  publish({ kind, startedAt: Date.now() });
  return runId;
}

/** True while the token's run was not discarded by a project change. */
export const isDictionaryRunCurrent = (token: number) => token === runId;

export function finishDictionaryRun(token: number, result?: { suggestedIds: string[]; affectedLineIds?: string[] }) {
  if (!isDictionaryRunCurrent(token)) return;
  const ids = result?.suggestedIds ?? [];
  window.clearTimeout(landedTimer);
  landedTimer = ids.length ? window.setTimeout(() => publish({ landedIds: new Set() }), AI_LANDED_MS) : undefined;
  publish({ kind: null, startedAt: null, suggestedIds: new Set([...state.suggestedIds, ...ids]), landedIds: new Set(ids), finished: state.finished + 1, pendingAffectedLineIds: result?.affectedLineIds ?? [] });
}

/** Returns and clears the regeneration offer a finished run left for the page that is open now. */
export function takePendingAffectedLines(): string[] {
  const pending = state.pendingAffectedLineIds;
  if (pending.length) publish({ pendingAffectedLineIds: [] });
  return pending;
}

/** The project was opened, closed or replaced: forget the run and its marks so nothing is applied to the new one. */
export function discardDictionaryRun() {
  runId += 1;
  window.clearTimeout(landedTimer);
  publish({ ...idle, finished: state.finished + 1 });
}

export function forgetSuggestedReading(id: string) {
  if (!state.suggestedIds.has(id)) return;
  publish({ suggestedIds: new Set([...state.suggestedIds].filter((item) => item !== id)) });
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
export const useDictionaryRun = () => useSyncExternalStore(subscribe, () => state);
