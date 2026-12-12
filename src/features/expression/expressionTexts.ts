/** Every user-visible string of the v5 expression palette, kept in one place for owner review. */
export const EXPRESSION_TEXTS = {
  searchPlaceholder: "表情・タグを検索",
  searchEmpty: "見つかりません",
  refusal: "同じ効果は重ねて使えません",
  tabs: { expression: "表情", sound: "音", scope: "範囲" },
  /** Existing wording, reused as is (also the accessible name of the search field and the tab list). */
  paletteTitle: "表情パレット",
  /** Accessible name of the variant bubble of an item (W21). */
  variantsOf: (label: string) => `${label}の細かい種類`,
} as const;

/** Every user-visible string of the line-head base delivery label and its picker (W9-W20). */
export const BASE_DELIVERY_TEXTS = {
  /** W9: the faint line-head label when nothing is set. */
  unset: "（指定なし）",
  /** W10: picker title and accessible name; W19 and W20 build on it. */
  title: "基本の話し方",
  /** W11 */
  none: "指定なし",
  /** W12 */
  customOpen: "カスタム...",
  /** W13 */
  customHeading: "カスタム",
  /** W14 */
  customPlaceholder: "英語で入力（例: calm, gentle）",
  /** W15 */
  customAdd: "追加",
  /** W16 */
  errorPattern: "英語の小文字・数字・空白・カンマ・アポストロフィ・ハイフンで、2〜80文字にしてください。",
  /** W17 */
  errorDuplicate: "すでに選ばれています。",
  /** W18 */
  errorTooLong: "組み合わせが長すぎます。選ぶ項目を減らしてください。",
  /** W19: accessible name of the line-head label. */
  labelName: (labels: string) => `基本の話し方：${labels}`,
  /** W20: tooltip of the line-head label (only when set). */
  labelTooltip: (tag: string) => `基本の話し方　${tag}`,
} as const;
