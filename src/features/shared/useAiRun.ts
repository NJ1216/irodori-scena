import { useCallback, useEffect, useRef, useState } from "react";
import { AI_LANDED_MS } from "./AiActivity";

export type AiRunResult<T> = { cancelled: false; value: T } | { cancelled: true };

/**
 * Runs one inline AI request at a time with an AbortSignal. A cancelled run resolves as cancelled at once, whatever
 * the request later does, so the caller returns to idle, leaves its field unchanged and shows no error. Unmounting
 * aborts the request in flight.
 */
export function useAiRun<K extends string = string>() {
  const [runningKey, setRunningKey] = useState<K | null>(null);
  const controller = useRef<AbortController | null>(null);
  const run = useCallback(async <T>(key: K, work: (signal: AbortSignal) => Promise<T>): Promise<AiRunResult<T>> => {
    const current = new AbortController();
    controller.current = current;
    setRunningKey(key);
    // A cancel settles the run at once, even while the work still waits for a save or a queue; the work sees the
    // aborted signal and must not start its request afterwards.
    const aborted = new Promise<never>((_resolve, reject) => current.signal.addEventListener("abort", () => reject(current.signal.reason), { once: true }));
    aborted.catch(() => undefined);
    try {
      // Started inside the try, and a synchronous throw becomes a rejection, so the run always returns to idle.
      const pending = new Promise<T>((resolve) => resolve(work(current.signal)));
      pending.catch(() => undefined);
      const value = await Promise.race([pending, aborted]);
      return current.signal.aborted ? { cancelled: true } : { cancelled: false, value };
    } catch (error) {
      if (current.signal.aborted) return { cancelled: true };
      throw error;
    } finally {
      if (controller.current === current) {
        controller.current = null;
        setRunningKey(null);
      }
    }
  }, []);
  const cancel = useCallback(() => controller.current?.abort(), []);
  // Leaving the screen stops the request, so the server does not keep working for a field that is gone.
  useEffect(() => () => controller.current?.abort(), []);
  return { runningKey, running: runningKey !== null, run, cancel };
}

/** A short "the result landed here" flag; pulse() turns it on for AI_LANDED_MS. */
export function useAiLanded() {
  const [landed, setLanded] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const pulse = useCallback(() => {
    window.clearTimeout(timer.current);
    setLanded(true);
    timer.current = window.setTimeout(() => setLanded(false), AI_LANDED_MS);
  }, []);
  return { landed, pulse };
}
