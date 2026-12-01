import { useState } from "react";
import "../update/app-update.css";
import { readUpdateCheckEnabled, writeUpdateCheckEnabled } from "../update/appUpdateSetting";

export function AppUpdateSetting() {
  const [enabled, setEnabled] = useState(() => readUpdateCheckEnabled());
  return (
    <div className="settings-panel-intro app-update-setting">
      <h2 id="app-update-settings-heading" tabIndex={-1}>
        アプリの更新
      </h2>
      <label className="choice-option">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(event) => {
            writeUpdateCheckEnabled(event.target.checked);
            setEnabled(event.target.checked);
          }}
        />
        <span>起動時に新しい版を確認する</span>
      </label>
    </div>
  );
}
