import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, checkAppUpdate } from "../../api";
import type { RhubarbStatus } from "../../types";
import { AppUpdateStartup } from "../update/AppUpdateStartup";
import { RhubarbStartupUpdate } from "./RhubarbStartupUpdate";

vi.mock("../../api", () => ({ api: { rhubarbStatus: vi.fn(), updateReadiness: vi.fn() }, checkAppUpdate: vi.fn(), downloadAppUpdate: vi.fn(), installAppUpdate: vi.fn(), openExternal: vi.fn() }));
const rhubarb = { installed: true, available: true, updateAvailable: true, ready: true, supported: true, version: "1.14.0-scena.2", license: "MIT" } as RhubarbStatus;
const model = { busy: null, waitForProjectPersistence: async () => true };
// Resolve the mocked checks first: act() holds state updates back until it returns.
const wait = async (ms: number) => {
  await act(async () => undefined);
  await act(async () => void (await new Promise((resolve) => setTimeout(resolve, ms))));
};

beforeEach(() => {
  localStorage.clear();
  vi.mocked(api.rhubarbStatus).mockResolvedValue(rhubarb);
  vi.mocked(checkAppUpdate).mockResolvedValue({ currentVersion: "1.1.0", latestVersion: "1.2.0", releaseUrl: "https://example.test/r", notes: "", installable: true });
});
afterEach(() => vi.clearAllMocks());

it("shows the app update toast beside the Rhubarb dialog without taking turns", async () => {
  render(
    <>
      <AppUpdateStartup model={model} />
      <RhubarbStartupUpdate />
    </>,
  );
  await wait(250);
  expect(screen.getByText("新しい版があります")).toBeInTheDocument();
  expect(screen.getByText("口パクLAB用アドオンを更新")).toBeInTheDocument();
  expect(screen.getAllByRole("dialog")).toHaveLength(1);
});
