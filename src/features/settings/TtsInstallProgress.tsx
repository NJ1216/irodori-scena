import { useEffect, useState, type ReactNode } from "react";
import type { TtsInstallJob } from "../../types";
import { formatElapsedClock } from "../shared/studio-utils";

const GIB = 1024 ** 3;

function useSecondClock(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return active ? now : 0;
}

function environmentDetail(job: TtsInstallJob, now: number): string {
  const elapsed = `経過 ${formatElapsedClock(Math.max(0, now - (job.stageStartedAt ?? now)) / 1000)}`;
  const download = job.environmentDownload;
  if (!download?.announcedCount) return elapsed;
  const gigabytes = (bytes: number) => (bytes / GIB).toFixed(1);
  return `${elapsed} ・ 部品 ${download.doneCount} / ${download.announcedCount} 個を取得済み（${gigabytes(download.doneBytes)} / ${gigabytes(download.announcedBytes)} GB）`;
}

/** Progress of a TTS asset installation; the engine environment stage, silent for many minutes, shows its elapsed time and downloads. */
export function TtsInstallProgress({ job, title, children }: { job: TtsInstallJob; title: string; children?: ReactNode }) {
  const preparing = job.state === "running" && job.stage === "environment";
  const now = useSecondClock(preparing);
  const progress = job.totalBytes ? Math.min(100, (job.downloadedBytes / job.totalBytes) * 100) : 0;
  return (
    <div className="tts-install-progress" role="status">
      <b>{title}</b>
      {preparing ? (
        <>
          <span>音声エンジンの部品を準備中です。数GBのダウンロードがあり、回線によっては30分以上かかります。</span>
          <small className="tts-install-detail">{environmentDetail(job, now)}</small>
          <div className="progress-bar">
            <i />
          </div>
        </>
      ) : (
        <>
          <span>{job.currentFile ?? job.stage}</span>
          <div className="progress-bar determinate">
            <i style={{ width: `${progress}%` }} />
          </div>
        </>
      )}
      {children}
    </div>
  );
}
