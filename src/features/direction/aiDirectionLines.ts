import type { StudioProject } from "../../types";
import { scriptLineNumberMap } from "../script/scriptLineNumbers";

export type DirectionLine = { id: string; characterId: string; label: string; scene: string; text: string };
/** `emoji` is the expression item: 表情EMOJI on v4.1, 表情タグ on a tags model (which adds `sound` and `scope`). */
export type Setting = "emoji" | "sound" | "scope" | "rate" | "gap" | "direction";
export type Removal = Setting;
/** The items the dialog shows for the current model; the others keep no meaning there. */
export const shownSettings = (tags: boolean): Setting[] => [...(tags ? (["emoji", "sound", "scope"] as const) : (["emoji"] as const)), "direction", "rate", "gap"];
export type TakeMode = "replace" | "append" | "none";
export type RangeKey = "rateMin" | "rateMax" | "gapMin" | "gapMax";

export function buildDirectionLines(project: StudioProject): DirectionLine[] {
  const numbers = scriptLineNumberMap(project);
  return project.scenes.flatMap((scene, sceneIndex) =>
    scene.lines
      .filter((line) => line.enabled !== false && line.text.trim() && line.characterId)
      .map((line) => ({
        id: line.id,
        characterId: line.characterId,
        label: String(numbers.get(line.id)),
        scene: scene.title || `シーン ${sceneIndex + 1}`,
        text: line.text,
      })),
  );
}
