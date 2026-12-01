import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { AppUpdateInfo } from "../../api";
import { AppUpdateToast, type AppUpdateToastProps } from "./AppUpdateToast";

const notes = ["### v1.2.0 からの変更", "#### 追加", "- 一つ目。詳細", "- 二つ目。", "- 三つ目。", "- 四つ目。", "- 五つ目。", "- 六つ目。"].join("\n");
const info: AppUpdateInfo = { currentVersion: "1.1.0", latestVersion: "1.2.0", releaseUrl: "https://example.test/r", notes, installable: true };
function props(over: Partial<AppUpdateToastProps> = {}): AppUpdateToastProps {
  return { info, phase: "idle", progress: null, busyReason: "", error: "", onLater: vi.fn(), onInstall: vi.fn(), onOpenNotes: vi.fn(), ...over };
}

it("shows the version line, at most three one-line headings, overflow and the notes link", () => {
  const p = props();
  render(<AppUpdateToast {...p} />);
  expect(screen.getByRole("status")).toHaveAccessibleName("新しい版があります");
  expect(screen.getByText("v1.2.0（いまの版 v1.1.0）")).toBeInTheDocument();
  expect(screen.getAllByRole("listitem")).toHaveLength(3);
  expect(screen.getByText(/一つ目。/)).toHaveAttribute("title", "一つ目。");
  expect(screen.getByText("ほか3件").closest(".app-update-more")).toContainElement(screen.getByRole("button", { name: "詳しく見る" }));
  fireEvent.click(screen.getByRole("button", { name: "詳しく見る" }));
  expect(p.onOpenNotes).toHaveBeenCalled();
  fireEvent.click(screen.getByText("今すぐ更新"));
  expect(p.onInstall).toHaveBeenCalled();
});

it("keeps 今すぐ更新 understated and dismisses with あとで or ×", () => {
  const p = props();
  render(<AppUpdateToast {...p} />);
  expect(screen.getByText("今すぐ更新")).toHaveClass("secondary");
  expect(screen.getByText("今すぐ更新")).not.toHaveClass("primary");
  fireEvent.click(screen.getByText("あとで"));
  fireEvent.click(screen.getByRole("button", { name: "閉じる" }));
  expect(p.onLater).toHaveBeenCalledTimes(2);
});

it("shows no headings when notes are empty but keeps the notes link", () => {
  render(<AppUpdateToast {...props({ info: { ...info, notes: "" } })} />);
  expect(screen.queryByRole("list")).toBeNull();
  expect(screen.queryByText(/^ほか/)).toBeNull();
  expect(screen.getByRole("button", { name: "詳しく見る" })).toBeInTheDocument();
});

it("mac shows the source line and only the × close", () => {
  render(<AppUpdateToast {...props({ info: { ...info, installable: false } })} />);
  expect(screen.getByText("ソースコードから更新してください（READMEの手順）")).toHaveClass("subtle");
  expect(screen.getByRole("button", { name: "閉じる" })).toBeInTheDocument();
  expect(screen.queryByText("今すぐ更新")).toBeNull();
  expect(screen.queryByText("あとで")).toBeNull();
});

it("replaces the buttons and × with determinate progress while downloading", () => {
  render(<AppUpdateToast {...props({ phase: "downloading", progress: { downloaded: 50, total: 100 } })} />);
  expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");
  expect(screen.queryByText("あとで")).toBeNull();
  expect(screen.queryByText("今すぐ更新")).toBeNull();
  expect(screen.queryByRole("button", { name: "閉じる" })).toBeNull();
});

it("shows no download text, buttons or × while preparing", () => {
  render(<AppUpdateToast {...props({ phase: "preparing" })} />);
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(screen.queryByText(/ダウンロード/)).toBeNull();
  expect(screen.queryByText("あとで")).toBeNull();
  expect(screen.queryByText("今すぐ更新")).toBeNull();
  expect(screen.queryByRole("button", { name: "閉じる" })).toBeNull();
});

it("shows busy reason and download error inline; error leaves only 閉じる", () => {
  const { rerender } = render(<AppUpdateToast {...props({ busyReason: "処理が終わってから更新してください" })} />);
  expect(screen.getByRole("alert")).toHaveTextContent("処理が終わってから更新してください");
  expect(screen.getByText("今すぐ更新")).toBeEnabled();
  rerender(<AppUpdateToast {...props({ error: "更新をダウンロードできませんでした。" })} />);
  expect(screen.getByRole("alert")).toHaveTextContent("更新をダウンロードできませんでした。");
  expect(screen.getByText("閉じる")).toBeEnabled();
  expect(screen.queryByText("今すぐ更新")).toBeNull();
});
