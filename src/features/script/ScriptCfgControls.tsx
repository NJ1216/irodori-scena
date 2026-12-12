import type { StudioProject } from "../../types";
import { EditableRangeControl } from "../shared/EditableRangeControl";
import { DoubleChevron } from "../shared/DoubleChevron";
import { useModelCapabilities } from "../shared/useModelCapabilities";
import { isCfgKey, lineCfgMeaning, type CfgKey } from "./cfgScaleLabels";

/** Project-wide labels; the two v5 scales reuse the per-line wording. */
const projectCfgLabel: Record<CfgKey, string> = { ...lineCfgMeaning, textCfg: "セリフへの追従", captionCfg: "声の指定への追従" };

export function ScriptCfgControls({ settings, onSettings }: { settings: StudioProject["settings"]; onSettings: (patch: Partial<StudioProject["settings"]>) => void }) {
  const scales = useModelCapabilities().cfgScales.filter((scale) => scale.scope === "line" && isCfgKey(scale.key));
  return (
    <details className="script-cfg-controls">
      <summary aria-label="CFG設定を開閉">
        <DoubleChevron className="script-cfg-chevron" />
      </summary>
      <div className="script-cfg-control-list">
        {scales.map(({ key, default: fallback }) => {
          const cfgKey = key as CfgKey;
          return <EditableRangeControl key={key} label={projectCfgLabel[cfgKey]} technicalLabel={key} value={settings[cfgKey] ?? fallback} minimum={0} maximum={10} step={0.1} onChange={(value) => onSettings({ [cfgKey]: value })} />;
        })}
      </div>
    </details>
  );
}
