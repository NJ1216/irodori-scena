import { useEffect, useState } from "react";
import { api } from "../../api";
import type { RhubarbStatus } from "../../types";
import { useStartupNoticeTurn } from "../shared/useStartupNoticeTurn";
import { RhubarbDialog } from "../settings/RhubarbSetting";

// Mounted for the studio session, so dismissal never persists across launches.
export function RhubarbStartupUpdate() {
  const [status, setStatus] = useState<RhubarbStatus | null>(null);
  const [dismissed, setDismissed] = useState(false);
  useEffect(() => {
    let active = true;
    void api
      .rhubarbStatus()
      .then((next) => {
        if (active && next.installed && next.available && next.updateAvailable) setStatus(next);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  const quiet = useStartupNoticeTurn(Boolean(status) && !dismissed);
  const close = () => setDismissed(true);
  return quiet && !dismissed && status ? <RhubarbDialog startupMode status={status} onClose={close} onReady={close} onChanged={setStatus} /> : null;
}
