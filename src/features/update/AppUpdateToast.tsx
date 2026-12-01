import "./app-update.css";
import type { AppUpdateInfo, AppUpdateProgress } from "../../api";
import { formatDecimalBytes } from "../shared/formatBytes";
import { FieldError } from "../shared/InlineValidation";
import { Toast } from "../shared/Toast";
import { extractReleaseHeadings } from "./releaseHeadings";

export const UPDATE_BUSY_REASON = "処理が終わってから更新してください";
export const UPDATE_DOWNLOAD_ERROR = "更新をダウンロードできませんでした。";
const MAC_LINE = "ソースコードから更新してください（READMEの手順）";
const MAX_HEADINGS = 3;

/** idle: choices open; preparing: checking readiness and saving; downloading: installer download runs. */
export type UpdatePhase = "idle" | "preparing" | "downloading";

export type AppUpdateToastProps = {
  info: AppUpdateInfo;
  phase: UpdatePhase;
  progress: AppUpdateProgress | null;
  busyReason: string;
  error: string;
  onLater: () => void;
  onInstall: () => void;
  onOpenNotes: () => void;
};

function Headings({ headings }: { headings: ReturnType<typeof extractReleaseHeadings>["headings"] }) {
  if (headings.length === 0) return null;
  return (
    <ul className="app-update-headings">
      {headings.map((heading, index) => (
        <li key={index}>
          {heading.group && <span className="app-update-group">{heading.group}</span>}
          <span className="app-update-heading" title={heading.text}>
            {heading.text}
          </span>
        </li>
      ))}
    </ul>
  );
}

function MoreRow({ remaining, onOpenNotes }: { remaining: number; onOpenNotes: () => void }) {
  return (
    <div className="app-update-more">
      {remaining > 0 && <span className="subtle">ほか{remaining}件</span>}
      <button type="button" className="quiet-button app-update-notes-link" onClick={onOpenNotes}>
        詳しく見る
        <span aria-hidden="true">↗</span>
      </button>
    </div>
  );
}

function DownloadProgress({ progress }: { progress: AppUpdateProgress | null }) {
  const total = progress?.total ?? 0;
  const downloaded = progress?.downloaded ?? 0;
  const known = total > 0;
  const percent = known ? Math.min(100, (downloaded / total) * 100) : 0;
  return (
    <div className="app-update-progress">
      <div>
        <span>更新をダウンロードしています…</span>
        {known && <b>{Math.round(percent)}%</b>}
      </div>
      <span className={`progress-bar${known ? " determinate" : ""}`} role="progressbar" aria-label="更新の取得状況" aria-valuemin={0} aria-valuemax={100} aria-valuenow={known ? Math.round(percent) : undefined}>
        <i style={known ? { width: `${percent}%` } : undefined} />
      </span>
      {known && (
        <small>
          {formatDecimalBytes(downloaded)} / {formatDecimalBytes(total)}
        </small>
      )}
    </div>
  );
}

function Actions({ props }: { props: AppUpdateToastProps }) {
  const { error, onLater, onInstall } = props;
  if (error) {
    return (
      <button type="button" className="quiet-button" onClick={onLater}>
        閉じる
      </button>
    );
  }
  return (
    <>
      <button type="button" className="quiet-button" onClick={onLater}>
        あとで
      </button>
      <button type="button" className="secondary" onClick={onInstall}>
        今すぐ更新
      </button>
    </>
  );
}

/** Non-modal bottom-right notice; progress replaces the buttons and the × while a download cannot be dismissed. */
export function AppUpdateToast(props: AppUpdateToastProps) {
  const { info, phase, progress, busyReason, error, onLater, onOpenNotes } = props;
  const working = phase !== "idle";
  const { headings, remaining } = extractReleaseHeadings(info.notes, MAX_HEADINGS);
  return (
    <Toast title="新しい版があります" description={`v${info.latestVersion}（いまの版 v${info.currentVersion}）`} onClose={working ? undefined : onLater} actions={working || !info.installable ? undefined : <Actions props={props} />}>
      <Headings headings={headings} />
      <MoreRow remaining={remaining} onOpenNotes={onOpenNotes} />
      {!info.installable && <p className="subtle">{MAC_LINE}</p>}
      {phase === "downloading" && <DownloadProgress progress={progress} />}
      {busyReason && (
        <p className="warning-text" role="alert">
          {busyReason}
        </p>
      )}
      <FieldError message={error} />
    </Toast>
  );
}
