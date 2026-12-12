import type { StudioProject } from "../../types";
import type { CfgKey } from "./cfgScaleLabels";
import { clamp } from "../shared/number";
import { STORED_SPEECH_RATE_RANGE, type SpeechRateRange } from "../shared/ModelCapabilitiesContext";

export type BatchLineNumericField = "speechRate" | CfgKey;

type FieldRule = {
  minimum: number;
  maximum: number;
  step: number;
  precision: number;
  fallback: number;
};

const fieldRules: Record<BatchLineNumericField, FieldRule> = {
  // 話速 bounds come from the selected model (speechRateRange); these are the stored range for an unknown model.
  speechRate: { minimum: STORED_SPEECH_RATE_RANGE.min, maximum: STORED_SPEECH_RATE_RANGE.max, step: 0.05, precision: 2, fallback: 1 },
  textCfg: { minimum: 0, maximum: 10, step: 0.1, precision: 1, fallback: 3 },
  voiceCfg: { minimum: 0, maximum: 10, step: 0.1, precision: 1, fallback: 5 },
  captionCfg: { minimum: 0, maximum: 10, step: 0.1, precision: 1, fallback: 3 },
  styleCfg: { minimum: 0, maximum: 10, step: 0.1, precision: 1, fallback: 5 },
  tagCfg: { minimum: 0, maximum: 10, step: 0.1, precision: 1, fallback: 5 },
};

function inheritedValue(project: StudioProject, field: BatchLineNumericField) {
  return project.settings[field] ?? fieldRules[field].fallback;
}

/** One ↑/↓ step. A value already outside the range (stored before the range applied, or on the other engine) is
 * left unchanged unless the step ends inside the range; a step never snaps it to the nearest edge. */
export function adjustedLineNumericValue(field: BatchLineNumericField, value: number | undefined, inherited: number, direction: -1 | 1, speechRateRange?: SpeechRateRange): number | undefined {
  const rule = fieldRules[field];
  const [minimum, maximum] = field === "speechRate" && speechRateRange ? [speechRateRange.min, speechRateRange.max] : [rule.minimum, rule.maximum];
  const factor = 10 ** rule.precision;
  const base = value ?? inherited;
  const stepped = Math.round((base + direction * rule.step) * factor) / factor;
  const inside = (number: number) => number >= minimum && number <= maximum;
  if (!inside(base) && !inside(stepped)) return value;
  return Math.round(clamp(stepped, minimum, maximum) * factor) / factor;
}

export function adjustSelectedLineNumericField(project: StudioProject, selectedLineIds: string[], field: BatchLineNumericField, directions: readonly (-1 | 1)[], speechRateRange?: SpeechRateRange): StudioProject {
  const selected = new Set(selectedLineIds);
  if (!project.scenes.some((scene) => scene.lines.some((line) => selected.has(line.id)))) return project;
  const inherited = inheritedValue(project, field);
  return {
    ...project,
    scenes: project.scenes.map((scene) => ({
      ...scene,
      lines: scene.lines.map((line) => (selected.has(line.id) ? { ...line, [field]: directions.reduce<number | undefined>((value, direction) => adjustedLineNumericValue(field, value, inherited, direction, speechRateRange), line[field]) } : line)),
    })),
  };
}

export function setSelectedLineNumericField(project: StudioProject, selectedLineIds: string[], field: BatchLineNumericField, value: number | undefined): StudioProject {
  const selected = new Set(selectedLineIds);
  if (!project.scenes.some((scene) => scene.lines.some((line) => selected.has(line.id)))) return project;
  return {
    ...project,
    scenes: project.scenes.map((scene) => ({
      ...scene,
      lines: scene.lines.map((line) => (selected.has(line.id) ? { ...line, [field]: value } : line)),
    })),
  };
}
