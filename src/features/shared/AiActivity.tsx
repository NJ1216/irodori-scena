import { useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";

/** How long a field that just received an AI result keeps its highlight. */
export const AI_LANDED_MS = 1600;
/** The running label adds the elapsed time from this many seconds on. */
export const AI_ELAPSED_AFTER_SECONDS = 5;

function classes(...names: Array<string | false | undefined>) {
  return names.filter(Boolean).join(" ");
}

function FlowBorder({ className }: { className?: string }) {
  return (
    <svg className={classes("scena-ai-flow", className)} aria-hidden="true">
      <rect width="100%" height="100%" />
    </svg>
  );
}

/** A press of a running button within this time is the second half of the press that started it, not a cancel. */
export const AI_CANCEL_ARM_MS = 500;

/** Elapsed seconds of the current run and whether a press may cancel it yet; both reset when a run starts. */
function useRunClock(running: boolean, since?: number) {
  const startedAt = useRef(0);
  const [clock, setClock] = useState({ seconds: 0, armed: false });
  useEffect(() => {
    if (!running) return;
    // A run owned above this button (it survives the page) hands in its real start, so a returning page keeps counting.
    startedAt.current = since ?? Math.max(startedAt.current, Date.now());
    const tick = () => {
      const ms = Date.now() - startedAt.current;
      setClock({ seconds: Math.floor(ms / 1000), armed: ms >= AI_CANCEL_ARM_MS });
    };
    tick();
    const arm = window.setTimeout(tick, AI_CANCEL_ARM_MS);
    const timer = window.setInterval(tick, 250);
    return () => {
      window.clearTimeout(arm);
      window.clearInterval(timer);
      setClock({ seconds: 0, armed: false });
    };
  }, [running, since]);
  /** Marks a start by this button's own press; a running press within AI_CANCEL_ARM_MS of it is not a cancel. */
  const markStart = () => (startedAt.current = Date.now());
  const tooSoon = () => Date.now() - startedAt.current < AI_CANCEL_ARM_MS;
  return { ...clock, markStart, tooSoon };
}

function RunningLabel({ seconds }: { seconds: number }) {
  const showElapsed = seconds >= AI_ELAPSED_AFTER_SECONDS;
  return (
    <span className="scena-ai-layer scena-ai-layer-run" data-elapsed={showElapsed ? seconds : undefined}>
      考え中
      <span className="scena-ai-dots" aria-hidden="true">
        <i>…</i>
      </span>
      {showElapsed && <span className="scena-ai-elapsed"> {seconds}秒</span>}
    </span>
  );
}

/** The action's name for the running label: an explicit aria-label, else the visible text without its ✦ mark. */
function actionName(children: ReactNode, ariaLabel: string | undefined) {
  if (ariaLabel) return ariaLabel;
  const text = (Array.isArray(children) ? children : [children]).filter((part) => typeof part === "string" || typeof part === "number").join("");
  return text.replace(/^[\s✦]+/u, "").trim();
}

function runningLabel(name: string, seconds: number, canCancel: boolean) {
  const elapsed = seconds >= AI_ELAPSED_AFTER_SECONDS ? ` ${seconds}秒` : "";
  return `${name ? `${name}: ` : ""}考え中${elapsed}${canCancel ? "。押すと中止します" : ""}`;
}

type AiActionButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onClick" | "children" | "type"> & {
  children: ReactNode;
  running: boolean;
  onClick: () => void;
  /** Present only for actions that can be stopped; pressing the running button calls it. */
  onCancel?: () => void;
  /** When the running action began (ms since epoch), for a run that outlives this button; defaults to its own press. */
  startedAt?: number | null;
};

/**
 * An inline AI button that shows 「考え中…」, the elapsed time and, when cancellable, 「✕ 中止」 on hover. Cancel is
 * armed only AI_CANCEL_ARM_MS after the start, so a double-click does not start and stop the same run.
 */
export function AiActionButton({ children, running, onClick, onCancel, startedAt, className, disabled, ...rest }: AiActionButtonProps) {
  const clock = useRunClock(running, startedAt ?? undefined);
  const cancellable = running && Boolean(onCancel);
  const canCancel = cancellable && clock.armed;
  return (
    <button
      {...rest}
      type="button"
      className={classes(className, "scena-ai-action", running && "is-running", canCancel && "can-cancel")}
      disabled={running ? false : disabled}
      aria-busy={running || undefined}
      aria-disabled={running && !cancellable ? true : undefined}
      aria-label={running ? runningLabel(actionName(children, rest["aria-label"]), clock.seconds, canCancel) : rest["aria-label"]}
      onClick={() => {
        if (!running) {
          clock.markStart();
          onClick();
        } else if (!clock.tooSoon()) onCancel?.();
      }}
    >
      {running && <FlowBorder />}
      <span className="scena-ai-action-label">
        <span className="scena-ai-layer scena-ai-layer-reserve" aria-hidden="true">
          考え中… 999秒
        </span>
        <span className="scena-ai-layer scena-ai-layer-idle">{children}</span>
        {running && <RunningLabel seconds={clock.seconds} />}
        {canCancel && (
          <span className="scena-ai-layer scena-ai-layer-cancel" aria-hidden="true">
            ✕ 中止
          </span>
        )}
      </span>
    </button>
  );
}

/**
 * Wraps the control that receives an AI result. Its first child gets the running look while busy and a short
 * highlight when the result lands; the caller makes that control read-only while busy.
 */
export function AiReceivingField({ busy, landed = false, className, children }: { busy: boolean; landed?: boolean; className?: string; children: ReactNode }) {
  return (
    <div className={classes("scena-ai-receiving", busy && "is-ai-busy", !busy && landed && "is-ai-landed", className)} aria-busy={busy || undefined}>
      {children}
      {busy && <FlowBorder />}
    </div>
  );
}
