import type { TtsCatalogItem } from "../../types";

const NEWEST_GENERATION = "v5";

/** The newest model generation; shared by the display order and the NEW tag. */
export function isNewestTtsModel(item: Pick<TtsCatalogItem, "generation">): boolean {
  return item.generation === NEWEST_GENERATION;
}

/** Display order of the add-model list: the v5 model first, the rest in recommendedOrder. Selection logic is untouched. */
export function orderTtsCatalogForDisplay(items: TtsCatalogItem[]): TtsCatalogItem[] {
  const rank = (item: TtsCatalogItem) => item.recommendedOrder ?? 99;
  const v5First = (item: TtsCatalogItem) => (isNewestTtsModel(item) ? 0 : 1);
  return [...items].sort((a, b) => v5First(a) - v5First(b) || rank(a) - rank(b));
}
