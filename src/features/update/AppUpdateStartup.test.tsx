import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, checkAppUpdate, downloadAppUpdate, installAppUpdate, openExternal } from "../../api";
import type { AppUpdateInfo } from "../../api";
import { APP_UPDATE_CHECK_KEY } from "./appUpdateSetting";
import { AppUpdateStartup } from "./AppUpdateStartup";

vi.mock("../../api", () => ({ api: { updateReadiness: vi.fn() }, checkAppUpdate: vi.fn(), downloadAppUpdate: vi.fn(), installAppUpdate: vi.fn(), openExternal: vi.fn() }));
const info: AppUpdateInfo = { currentVersion: "1.1.0", latestVersion: "1.2.0", releaseUrl: "https://example.test/r", notes: "### v1.2.0 からの変更\n#### 追加\n- 一つ目。\n- 二つ目。\n- 三つ目。\n- 四つ目。\n- 五つ目。", installable: true };
const idle = { busy: null as string | null, waitForProjectPersistence: vi.fn(async () => true) };
const settle = () => act(async () => void (await new Promise((resolve) => setTimeout(resolve, 150))));

beforeEach(() => {
  localStorage.clear();
  vi.mocked(checkAppUpdate).mockResolvedValue(info);
  vi.mocked(openExternal).mockResolvedValue(undefined);
  vi.mocked(api.updateReadiness).mockResolvedValue({ ready: true, reasons: [] });
  vi.mocked(downloadAppUpdate).mockResolvedValue(null);
  vi.mocked(installAppUpdate).mockReturnValue(new Promise(() => undefined));
  idle.waitForProjectPersistence.mockResolvedValue(true);
});
afterEach(() => vi.clearAllMocks());

it("does not check when the setting is off", async () => {
  localStorage.setItem(APP_UPDATE_CHECK_KEY, "false");
  render(<AppUpdateStartup model={idle} />);
  await settle();
  expect(checkAppUpdate).not.toHaveBeenCalled();
  expect(screen.queryByRole("status")).toBeNull();
});

it.each([null, "reject"])("stays silent when the check returns %s", async (mode) => {
  if (mode) vi.mocked(checkAppUpdate).mockRejectedValue(new Error("offline"));
  else vi.mocked(checkAppUpdate).mockResolvedValue(null);
  render(<AppUpdateStartup model={idle} />);
  await settle();
  expect(screen.queryByRole("status")).toBeNull();
});

it("shows the toast and opens the release page", async () => {
  render(<AppUpdateStartup model={idle} />);
  expect(await screen.findByText("v1.2.0（いまの版 v1.1.0）")).toBeInTheDocument();
  expect(screen.getByText("ほか2件")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "詳しく見る" }));
  expect(openExternal).toHaveBeenCalledWith("https://example.test/r");
});

it("あとで closes for this launch only", async () => {
  const view = render(<AppUpdateStartup model={idle} />);
  fireEvent.click(await screen.findByText("あとで"));
  await settle();
  expect(screen.queryByRole("status")).toBeNull();
  view.unmount();
  render(<AppUpdateStartup model={idle} />);
  expect(await screen.findByText("あとで")).toBeInTheDocument();
});

it("does not wait for or block other dialogs", async () => {
  render(
    <>
      <section role="dialog">Setup</section>
      <AppUpdateStartup model={idle} />
    </>,
  );
  expect(await screen.findByText("今すぐ更新")).toBeInTheDocument();
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(document.querySelector(".modal-backdrop")).toBeNull();
});

it("refuses update while the studio is busy", async () => {
  render(<AppUpdateStartup model={{ ...idle, busy: "export" }} />);
  fireEvent.click(await screen.findByText("今すぐ更新"));
  expect(await screen.findByText("処理が終わってから更新してください")).toBeInTheDocument();
  expect(downloadAppUpdate).not.toHaveBeenCalled();
  expect(installAppUpdate).not.toHaveBeenCalled();
  expect(screen.getByText("今すぐ更新")).toBeEnabled();
});

it("refuses update when the API reports not ready", async () => {
  vi.mocked(api.updateReadiness).mockResolvedValue({ ready: false, reasons: ["job"] });
  render(<AppUpdateStartup model={idle} />);
  fireEvent.click(await screen.findByText("今すぐ更新"));
  expect(await screen.findByText("処理が終わってから更新してください")).toBeInTheDocument();
  expect(installAppUpdate).not.toHaveBeenCalled();
});

it("flushes saves before downloading and checks again before installing, with progress and locked buttons", async () => {
  const order: string[] = [];
  idle.waitForProjectPersistence.mockImplementation(async () => (order.push("flush"), true));
  vi.mocked(api.updateReadiness).mockImplementation(async () => (order.push("ready"), { ready: true, reasons: [] }));
  let finishDownload: () => void = () => undefined;
  vi.mocked(downloadAppUpdate).mockImplementation((onProgress) => {
    order.push("download");
    onProgress({ downloaded: 25, total: 100 });
    return new Promise((resolve) => (finishDownload = () => resolve(null)));
  });
  vi.mocked(installAppUpdate).mockImplementation(() => (order.push("install"), new Promise(() => undefined)));
  render(<AppUpdateStartup model={idle} />);
  fireEvent.click(await screen.findByText("今すぐ更新"));
  await waitFor(() => expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25"));
  expect(screen.queryByText("あとで")).toBeNull();
  expect(screen.queryByText("今すぐ更新")).toBeNull();
  await act(async () => finishDownload());
  await waitFor(() => expect(installAppUpdate).toHaveBeenCalled());
  expect(order).toEqual(["ready", "flush", "download", "ready", "flush", "install"]);
  expect(screen.queryByText("今すぐ更新")).toBeNull();
});

it("reads the studio's current busy state after the download and refuses to install", async () => {
  let finishDownload: () => void = () => undefined;
  vi.mocked(downloadAppUpdate).mockImplementation(() => new Promise((resolve) => (finishDownload = () => resolve(null))));
  const view = render(<AppUpdateStartup model={idle} />);
  fireEvent.click(await screen.findByText("今すぐ更新"));
  await waitFor(() => expect(downloadAppUpdate).toHaveBeenCalled());
  view.rerender(<AppUpdateStartup model={{ ...idle, busy: "export" }} />);
  await act(async () => finishDownload());
  expect(await screen.findByText("処理が終わってから更新してください")).toBeInTheDocument();
  expect(installAppUpdate).not.toHaveBeenCalled();
  expect(screen.getByText("今すぐ更新")).toBeEnabled();
});

it("does not install when work started during the download, and installs the kept download later", async () => {
  render(<AppUpdateStartup model={idle} />);
  vi.mocked(api.updateReadiness)
    .mockResolvedValueOnce({ ready: true, reasons: [] })
    .mockResolvedValueOnce({ ready: false, reasons: ["job"] });
  fireEvent.click(await screen.findByText("今すぐ更新"));
  expect(await screen.findByText("処理が終わってから更新してください")).toBeInTheDocument();
  expect(installAppUpdate).not.toHaveBeenCalled();
  expect(screen.getByText("今すぐ更新")).toBeEnabled();
  fireEvent.click(screen.getByText("今すぐ更新"));
  await waitFor(() => expect(installAppUpdate).toHaveBeenCalledTimes(1));
  expect(downloadAppUpdate).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("処理が終わってから更新してください")).toBeNull();
});

it("stays in a preparing state, without download text, until the saves are flushed", async () => {
  let finish: (saved: boolean) => void = () => undefined;
  idle.waitForProjectPersistence.mockImplementation(() => new Promise<boolean>((resolve) => (finish = resolve)));
  vi.mocked(downloadAppUpdate).mockReturnValue(new Promise(() => undefined));
  render(<AppUpdateStartup model={idle} />);
  fireEvent.click(await screen.findByText("今すぐ更新"));
  await waitFor(() => expect(idle.waitForProjectPersistence).toHaveBeenCalled());
  expect(screen.queryByText("今すぐ更新")).toBeNull();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(downloadAppUpdate).not.toHaveBeenCalled();
  await act(async () => finish(true));
  expect(await screen.findByRole("progressbar")).toBeInTheDocument();
});

it.each(["download", "install"])("shows the download error with 閉じる when %s rejects", async (step) => {
  vi.mocked(step === "download" ? downloadAppUpdate : installAppUpdate).mockRejectedValue(new Error("network"));
  render(<AppUpdateStartup model={idle} />);
  fireEvent.click(await screen.findByText("今すぐ更新"));
  expect(await screen.findByText("更新をダウンロードできませんでした。")).toBeInTheDocument();
  expect(screen.getByText("閉じる")).toBeEnabled();
  expect(screen.queryByText("今すぐ更新")).toBeNull();
});

it("shows the download error when install returns without the app exiting", async () => {
  vi.mocked(installAppUpdate).mockResolvedValue(null);
  render(<AppUpdateStartup model={idle} />);
  fireEvent.click(await screen.findByText("今すぐ更新"));
  expect(await screen.findByText("更新をダウンロードできませんでした。")).toBeInTheDocument();
  expect(screen.getByText("閉じる")).toBeEnabled();
});
