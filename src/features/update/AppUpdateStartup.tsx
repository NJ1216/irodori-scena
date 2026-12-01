import { useEffect, useRef, useState } from "react";
import { api, checkAppUpdate, downloadAppUpdate, installAppUpdate, openExternal } from "../../api";
import type { AppUpdateInfo, AppUpdateProgress } from "../../api";
import { AppUpdateToast, type UpdatePhase, UPDATE_BUSY_REASON, UPDATE_DOWNLOAD_ERROR } from "./AppUpdateToast";
import { readUpdateCheckEnabled } from "./appUpdateSetting";

type StudioHandle = { busy: string | null; waitForProjectPersistence: () => Promise<boolean> };

async function readyToStop(model: StudioHandle): Promise<boolean> {
  if (model.busy) return false;
  const readiness = await api.updateReadiness().catch(() => ({ ready: false, reasons: [] as string[] }));
  if (!readiness.ready) return false;
  // Pending edits must reach disk before the installer closes the app.
  return model.waitForProjectPersistence();
}

// Mounted for the studio session, so "あとで" only lasts until the next launch.
export function AppUpdateStartup({ model }: { model: StudioHandle }) {
  const [info, setInfo] = useState<AppUpdateInfo | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const [phase, setPhase] = useState<UpdatePhase>("idle");
  const [progress, setProgress] = useState<AppUpdateProgress | null>(null);
  const [busyReason, setBusyReason] = useState("");
  const [error, setError] = useState("");
  // The verified installer stays in Rust, so a refused install can retry without downloading again.
  const [downloaded, setDownloaded] = useState(false);
  // The toast is non-modal, so the studio can start work during a download: read its current state, not the one captured at the click.
  const modelRef = useRef(model);
  useEffect(() => {
    modelRef.current = model;
  }, [model]);
  useEffect(() => {
    if (!readUpdateCheckEnabled()) return;
    let active = true;
    void checkAppUpdate()
      .then((next) => {
        if (active && next) setInfo(next);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  if (!info || dismissed) return null;
  const refuseWhileBusy = () => {
    setBusyReason(UPDATE_BUSY_REASON);
    setPhase("idle");
  };
  const install = async () => {
    if (phase !== "idle") return;
    setPhase("preparing");
    setBusyReason("");
    setError("");
    try {
      if (!(await readyToStop(modelRef.current))) return refuseWhileBusy();
      if (!downloaded) {
        setPhase("downloading");
        await downloadAppUpdate(setProgress);
        setDownloaded(true);
        setPhase("preparing");
        // A download can take minutes; work started meanwhile must not be cut off.
        if (!(await readyToStop(modelRef.current))) return refuseWhileBusy();
      }
      await installAppUpdate();
      // The installer exits the app on success, so returning here means it did not start.
      setError(UPDATE_DOWNLOAD_ERROR);
    } catch {
      setError(UPDATE_DOWNLOAD_ERROR);
    }
    setPhase("idle");
  };
  return <AppUpdateToast info={info} phase={phase} progress={progress} busyReason={busyReason} error={error} onLater={() => setDismissed(true)} onInstall={() => void install()} onOpenNotes={() => void openExternal(info.releaseUrl).catch(() => undefined)} />;
}
