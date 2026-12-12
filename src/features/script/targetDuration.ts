import { clamp } from "../shared/number";
export function normalizeTargetDuration(value: number) {
  return Math.round(clamp(value, 0.5, 30) * 10) / 10;
}
