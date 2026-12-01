import { describe, expect, it } from "vitest";

import { extractReleaseHeadings } from "./releaseHeadings";

const BODY = ["## v26.11.28", "", "### v26.11.28 からの変更", "", "#### 修正", "- 起動直後の音声モデル読み込み中でも、プロジェクトを開いたり新しく作ったりできるようになりました。細かい説明。", "- 二つ目の修正です。詳細。", "", "#### 改善", "- 三つ目の改善です。", "", "### 対象OS", "- macOS。"].join("\n");

describe("extractReleaseHeadings", () => {
  it("takes the first sentence of each bullet in the first からの変更 section", () => {
    const result = extractReleaseHeadings(BODY);
    expect(result.headings).toEqual([
      {
        group: "修正",
        text: "起動直後の音声モデル読み込み中でも、プロジェクトを開いたり新しく作ったりできるようになりました。",
      },
      { group: "修正", text: "二つ目の修正です。" },
      { group: "改善", text: "三つ目の改善です。" },
    ]);
    expect(result.remaining).toBe(0);
  });

  it("limits to four and counts the rest", () => {
    const bullets = Array.from({ length: 6 }, (_, i) => `- 項目${i}。`);
    const body = ["### v1 からの変更", "#### 修正", ...bullets].join("\n");
    const result = extractReleaseHeadings(body);
    expect(result.headings).toHaveLength(4);
    expect(result.remaining).toBe(2);
  });

  it("ignores sections other than the first からの変更 section", () => {
    const body = ["### v2 からの変更", "- 一つ目。", "### 対象OS", "- OS項目。", "### v1 からの変更", "- 古い項目。"].join("\n");
    expect(extractReleaseHeadings(body).headings).toEqual([{ group: "", text: "一つ目。" }]);
  });

  it("strips markdown emphasis, links and code", () => {
    const body = "### v1 からの変更\n- **台本**：[Irodori](https://x) `a`";
    expect(extractReleaseHeadings(body).headings[0].text).toBe("台本：Irodori a");
  });

  it("keeps a bullet without 。 whole and skips empty bullets", () => {
    const body = "### v1 からの変更\n- 句点なし\n- \n- **  **\n- 次。";
    expect(extractReleaseHeadings(body).headings.map((h) => h.text)).toEqual(["句点なし", "次。"]);
  });

  it("keeps earlier bullets when the body is truncated mid-bullet", () => {
    const body = "### v1 からの変更\n#### 修正\n- 完全な項目。\n- 途中で切れ";
    expect(extractReleaseHeadings(body).headings.map((h) => h.text)).toEqual(["完全な項目。", "途中で切れ"]);
  });

  it("returns no headings when the section is missing", () => {
    expect(extractReleaseHeadings("## notes\n- a。")).toEqual({
      headings: [],
      remaining: 0,
    });
  });

  it("removes emoji runs from heading text", () => {
    const body = "### v1 からの変更\n- 🎉🎉直しました✨。";
    expect(extractReleaseHeadings(body).headings[0].text).toBe("直しました。");
  });
});
