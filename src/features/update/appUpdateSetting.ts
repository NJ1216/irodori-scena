export const APP_UPDATE_CHECK_KEY = "scena-app-update-check";

type SettingStorage = Pick<Storage, "getItem" | "setItem">;

function defaultStorage(): SettingStorage | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

export function readUpdateCheckEnabled(storage: SettingStorage | null = defaultStorage()): boolean {
  try {
    return storage?.getItem(APP_UPDATE_CHECK_KEY) !== "false";
  } catch {
    return true;
  }
}

export function writeUpdateCheckEnabled(value: boolean, storage: SettingStorage | null = defaultStorage()): void {
  try {
    storage?.setItem(APP_UPDATE_CHECK_KEY, String(value));
  } catch {
    // Storage may be unavailable; the setting then simply keeps its default.
  }
}
