/** Bounds `value` to [min, max]. When min exceeds max the result is min, matching Math.max(min, Math.min(max, value)). */
export function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}
