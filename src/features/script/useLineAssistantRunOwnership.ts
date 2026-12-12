import { useEffect, useRef } from "react";
import { api } from "../../api";
import type { ScriptAssistantJob } from "./scriptAssistantTypes";

/**
 * The line assistant dialog owns its run: whichever way it is left (close, backdrop, Escape, or unmounting with the
 * page), the generation job is cancelled on the server and the busy lock is released. The refine request is aborted
 * by its own hook. Returns a marker for a close that has already cancelled the job, so unmounting does not repeat it.
 */
export function useLineAssistantRunOwnership(state: { job: ScriptAssistantJob | null; running: boolean; busy: string | null; onBusy: (value: string | null) => void }) {
  const latest = useRef(state);
  useEffect(() => {
    latest.current = state;
  });
  useEffect(
    () => () => {
      const { job, running, busy, onBusy } = latest.current;
      if (running && job) void Promise.resolve(api.cancelScriptAssistantJob(job.id)).catch(() => undefined);
      if (busy?.startsWith("script-assistant")) onBusy(null);
    },
    [],
  );
  return { markJobCancelled: () => void (latest.current = { ...latest.current, running: false }) };
}
