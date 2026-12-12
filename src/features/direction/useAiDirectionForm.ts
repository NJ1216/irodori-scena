import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import type { DraftJob, StudioProject } from "../../types";
import type { ProjectEditSession, ProjectOperation } from "../studio/projectEditSession";
import { IRODORI_EMOJI_PALETTE } from "../shared/studio-utils";
import { buildDirectionLines, shownSettings, type RangeKey, type Removal, type Setting, type TakeMode } from "./aiDirectionLines";
import { useAiDirectionProgress } from "./useAiDirectionProgress";
import { useInlineValidation } from "../shared/useInlineValidation";
import { useModelCapabilities } from "../shared/useModelCapabilities";
import { DEFAULT_AI_SPEECH_RATE_RANGE, type SpeechRateRange } from "../shared/ModelCapabilitiesContext";
import { directionExpressionFields, expressionActivity } from "./aiDirectionPayload";
import { errorMessage } from "../../api-failure";

type CompleteHandler = (project: StudioProject, lineIds: string[], takeMode: TakeMode, operation: ProjectOperation) => void;

type Options = {
  project: StudioProject;
  projectSession: ProjectEditSession;
  onClose: () => void;
  onComplete: CompleteHandler;
  onNotice: (message: string) => void;
};

function useSettingToggles() {
  const [selected, setSelected] = useState<Record<Setting, boolean>>({ emoji: true, sound: true, scope: true, rate: true, gap: true, direction: true });
  const [removed, setRemoved] = useState<Record<Removal, boolean>>({ emoji: false, sound: false, scope: false, rate: false, gap: false, direction: false });
  const toggleDirectionMode = (key: Setting) => {
    if (selected[key]) {
      setSelected((value) => ({ ...value, [key]: false }));
      setRemoved((value) => ({ ...value, [key]: true }));
      return;
    }
    if (removed[key]) {
      setRemoved((value) => ({ ...value, [key]: false }));
      return;
    }
    setSelected((value) => ({ ...value, [key]: true }));
  };
  return { selected, removed, toggleDirectionMode };
}

const RANGE_ORDER_MESSAGE = "話速と発話間隔は、最小値が最大値以下になる数値で入力してください。";

/** The first problem of the number ranges at the run button: order, then the model's 話速 range. Drafts are not changed. */
function rangeProblem(selected: Record<Setting, boolean>, ranges: Record<RangeKey, string>, rate: SpeechRateRange): { message: string; field: "rate" | "gap" } | null {
  const ordered = (min: string, max: string) => min.trim() !== "" && max.trim() !== "" && Number.isFinite(Number(min)) && Number.isFinite(Number(max)) && Number(min) <= Number(max);
  if (selected.rate && !ordered(ranges.rateMin, ranges.rateMax)) return { message: RANGE_ORDER_MESSAGE, field: "rate" };
  if (selected.gap && !ordered(ranges.gapMin, ranges.gapMax)) return { message: RANGE_ORDER_MESSAGE, field: "gap" };
  if (selected.rate && (Number(ranges.rateMin) < rate.min || Number(ranges.rateMax) > rate.max)) return { message: `話速は${rate.min}〜${rate.max}の範囲で入力してください。`, field: "rate" };
  return null;
}

function useRangeDrafts() {
  const [ranges, setRanges] = useState<Record<RangeKey, string>>({ rateMin: String(DEFAULT_AI_SPEECH_RATE_RANGE.min), rateMax: String(DEFAULT_AI_SPEECH_RATE_RANGE.max), gapMin: "0", gapMax: "5" });
  const setRange = (key: RangeKey, value: string) => setRanges((current) => ({ ...current, [key]: value }));
  return { ranges, setRange };
}

const isRunning = (job: DraftJob | null) => Boolean(job && ["planning", "generating"].includes(job.status));

/**
 * Asks the server to stop a direction job that is still running. The job writes the project line by line, and a job
 * that already committed refuses the cancel (409), so when the cancel did not stop it cleanly, or lines were already
 * applied, the project is reloaded through reload() even though the dialog is gone; otherwise the screen would keep a
 * stale copy that the next save would write back.
 */
function stopRunningJob(job: DraftJob | null, reload: { current: () => Promise<void> }) {
  if (!job || !isRunning(job)) return;
  void Promise.resolve(api.cancelAiJob(job.id))
    .then(
      (stopped) => (stopped?.performanceCompletedLines ? reload.current() : undefined),
      () => reload.current(),
    )
    .catch(() => undefined);
}

/**
 * The dialog owns its direction job: the latest job is kept in a ref so that leaving the dialog by any route cancels
 * it, and reload() refreshes the project afterwards even once the dialog is gone.
 */
function useDirectionJobOwnership({ projectSession, onComplete }: Pick<Options, "projectSession" | "onComplete">) {
  const [job, setJobState] = useState<DraftJob | null>(null);
  const jobRef = useRef<DraftJob | null>(null);
  const alive = useRef(true);
  const operation = useRef<ProjectOperation | null>(null);
  const reload = useRef<() => Promise<void>>(async () => {});
  useEffect(() => {
    reload.current = async () => {
      // Same project, not same generation: an undo/redo in between bumps the generation but must not skip the reload.
      const token = operation.current;
      const sameProject = () => token !== null && projectSession.savedProject()?.id === token.projectId;
      if (!token || !sameProject()) return;
      const fresh = await api.project();
      // Merged against the project the job started from, so edits made since are kept.
      if (sameProject()) onComplete(fresh, [], "none", { ...projectSession.capture(), base: token.base });
    };
  });
  const setJob = (next: DraftJob | null) => {
    jobRef.current = next;
    setJobState(next);
  };
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      stopRunningJob(jobRef.current, reload);
    };
  }, []);
  return { job, setJob, jobRef, alive, operation, reload };
}

export function useAiDirectionForm({ project, projectSession, onClose, onComplete, onNotice }: Options) {
  const lines = useMemo(() => buildDirectionLines(project), [project]);
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(Math.max(0, lines.length - 1));
  const [overwriteExisting, setOverwriteExisting] = useState(false);
  const { selected, removed, toggleDirectionMode } = useSettingToggles();
  const { expressionControl, speechRateRange } = useModelCapabilities();
  const tags = expressionControl === "tags";
  const [castEmoji, setCastEmoji] = useState<Record<string, boolean>>({});
  const [castTag, setCastTag] = useState<Record<string, boolean>>({});
  const [allowed, setAllowed] = useState<string[]>(IRODORI_EMOJI_PALETTE.map(([emoji]) => emoji));
  const { ranges, setRange: setRangeDraft } = useRangeDrafts();
  const validation = useInlineValidation();
  const setRange = (key: RangeKey, value: string) => {
    setRangeDraft(key, value);
    validation.clear(key.startsWith("rate") ? "rate" : "gap");
  };
  const [takeMode, setTakeMode] = useState<TakeMode>("append");
  const { job, setJob, jobRef, alive, operation, reload } = useDirectionJobOwnership({ projectSession, onComplete });
  const dismiss = () => {
    stopRunningJob(jobRef.current, reload);
    onClose();
  };
  const running = isRunning(job);
  useAiDirectionProgress({ running, job, setJob, operation, projectSession, takeMode, onClose, onComplete, onNotice });
  const targetCastIds = [...new Set(lines.slice(start, end + 1).map((line) => line.characterId))];
  const targetCasts = targetCastIds.map((id) => project.characters.find((character) => character.id === id)).filter((character) => character !== undefined);
  const { emojiActive, tagActive, castStep } = expressionActivity(tags, selected, targetCastIds, castEmoji, castTag);
  const parsedRanges = [ranges.rateMin, ranges.rateMax, ranges.gapMin, ranges.gapMax].map(Number);
  const execute = async () => {
    const problem = rangeProblem(selected, ranges, speechRateRange);
    if (problem) {
      validation.report(problem.message, problem.field);
      return;
    }
    try {
      const result = await projectSession.runServer((token) => {
        operation.current = token;
        return api.startAiJob({
          mode: "direction",
          line_ids: lines.slice(start, end + 1).map((line) => line.id),
          ...directionExpressionFields({ control: expressionControl, selected, removed, castIds: targetCastIds, castEmoji, castTag }),
          direction_speech_rate: selected.rate,
          gap_seconds: selected.gap,
          stage_direction: selected.direction,
          remove_speech_rate: removed.rate,
          remove_gap_seconds: removed.gap,
          remove_stage_direction: removed.direction,
          overwrite_existing: overwriteExisting,
          ...(tags ? {} : { allowed_emojis: allowed }),
          speech_rate_min: selected.rate ? parsedRanges[0] : DEFAULT_AI_SPEECH_RATE_RANGE.min,
          speech_rate_max: selected.rate ? parsedRanges[1] : DEFAULT_AI_SPEECH_RATE_RANGE.max,
          gap_min: selected.gap ? parsedRanges[2] : 0,
          gap_max: selected.gap ? parsedRanges[3] : 5,
        });
      });
      if (!result) return;
      // Dismissed while the start request was still queued: the job exists now, so stop it.
      if (alive.current) setJob(result);
      else stopRunningJob(result, reload);
    } catch (error) {
      onNotice(`AI演出を開始できません: ${errorMessage(error)}`);
    }
  };
  const enabled = emojiActive || tagActive || selected.rate || selected.gap || selected.direction || shownSettings(tags).some((key) => removed[key]);
  return {
    lines,
    start,
    setStart,
    end,
    setEnd,
    overwriteExisting,
    setOverwriteExisting,
    selected,
    removed,
    toggleDirectionMode,
    castEmoji,
    setCastEmoji,
    castTag,
    setCastTag,
    tags,
    allowed,
    setAllowed,
    ranges,
    setRange,
    takeMode,
    setTakeMode,
    job,
    setJob,
    dismiss,
    running,
    targetCasts,
    emojiActive,
    castStep,
    rangeError: validation.fieldError("rate") || validation.fieldError("gap"),
    rangeErrorField: validation.fieldError("rate") ? ("rate" as const) : validation.fieldError("gap") ? ("gap" as const) : null,
    execute,
    enabled,
  };
}
