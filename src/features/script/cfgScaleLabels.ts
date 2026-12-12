import type { StudioSettings } from "../../types";

export type CfgKey = "textCfg" | "voiceCfg" | "captionCfg" | "styleCfg" | "tagCfg";

/** What each per-line CFG scale follows, shown beside its key. Keys the editor does not know are not rendered. */
export const lineCfgMeaning: Record<CfgKey, string> = {
  textCfg: "台詞への追従",
  voiceCfg: "基準ボイスへの追従",
  captionCfg: "ト書きへの追従",
  styleCfg: "スタイル指定への追従",
  tagCfg: "タグへの追従",
};

export const isCfgKey = (key: string): key is CfgKey => Object.hasOwn(lineCfgMeaning, key);

export type CfgDefaults = Partial<Pick<StudioSettings, CfgKey>>;
