import { expect, it } from "vitest";
import { APP_UPDATE_CHECK_KEY, readUpdateCheckEnabled, writeUpdateCheckEnabled } from "./appUpdateSetting";

function memory(initial?: string) {
  const data = new Map<string, string>(initial === undefined ? [] : [[APP_UPDATE_CHECK_KEY, initial]]);
  return { getItem: (key: string) => data.get(key) ?? null, setItem: (key: string, value: string) => void data.set(key, value) };
}

it("defaults to enabled and only an explicit false disables", () => {
  expect(readUpdateCheckEnabled(memory())).toBe(true);
  expect(readUpdateCheckEnabled(memory("true"))).toBe(true);
  expect(readUpdateCheckEnabled(memory("false"))).toBe(false);
});

it("round-trips through storage and tolerates missing storage", () => {
  const storage = memory();
  writeUpdateCheckEnabled(false, storage);
  expect(readUpdateCheckEnabled(storage)).toBe(false);
  expect(() => writeUpdateCheckEnabled(true, null)).not.toThrow();
  expect(readUpdateCheckEnabled(null)).toBe(true);
});
