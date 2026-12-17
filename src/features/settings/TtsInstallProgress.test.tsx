import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { TtsInstallJob } from "../../types";
import { TtsInstallProgress } from "./TtsInstallProgress";

const GIB = 1024 ** 3;
const job = (extra: Partial<TtsInstallJob> = {}) => ({ id: "job", assetKind: "engine", assetId: "engine", state: "running", stage: "downloading", downloadedBytes: 25, totalBytes: 100, currentFile: "engine.tar.gz", error: null, ...extra }) as TtsInstallJob;

afterEach(() => vi.useRealTimers());

it("shows the file and a determinate bar while files download", () => {
  const { container } = render(<TtsInstallProgress job={job()} title="必要な資産を導入中" />);
  expect(screen.getByText("engine.tar.gz")).toBeInTheDocument();
  expect(container.querySelector(".progress-bar.determinate i")).toHaveStyle({ width: "25%" });
});

it("explains the long engine preparation with elapsed time and uv downloads", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(2026, 11, 18, 12, 0, 0));
  const started = Date.now() - (12 * 60 + 5) * 1000;
  const environmentDownload = { announcedCount: 14, doneCount: 5, announcedBytes: 4.3 * GIB, doneBytes: 1.1 * GIB };
  const { container } = render(<TtsInstallProgress job={job({ stage: "environment", currentFile: "Python 3.10 / inference dependencies", stageStartedAt: started, environmentDownload })} title="必要な資産を導入中" />);
  expect(screen.getByText("音声エンジンの部品を準備中です。数GBのダウンロードがあり、回線によっては30分以上かかります。")).toBeInTheDocument();
  expect(screen.getByText("経過 12:05 ・ 部品 5 / 14 個を取得済み（1.1 / 4.3 GB）")).toBeInTheDocument();
  expect(screen.queryByText("Python 3.10 / inference dependencies")).not.toBeInTheDocument();
  expect(container.querySelector(".progress-bar:not(.determinate)")).not.toBeNull();
  act(() => vi.advanceTimersByTime(60_000));
  expect(screen.getByText(/^経過 13:05/)).toBeInTheDocument();
});

it("shows only the elapsed time before uv announces a download", () => {
  render(<TtsInstallProgress job={job({ stage: "environment", stageStartedAt: Date.now(), environmentDownload: { announcedCount: 0, doneCount: 0, announcedBytes: 0, doneBytes: 0 } })} title="必要な資産を導入中" />);
  expect(screen.getByText(/^経過 0:0\d$/)).toBeInTheDocument();
});

it("falls back to the ordinary display when a finished job keeps the environment stage", () => {
  render(<TtsInstallProgress job={job({ state: "failed", stage: "environment", stageStartedAt: Date.now() })} title="導入に失敗しました" />);
  expect(screen.queryByText(/^経過/)).not.toBeInTheDocument();
});
