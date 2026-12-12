import { expect, test } from "@playwright/test";
import { installMockApi } from "./mock-api";

test("the three AI screens show the tag wording and no emoji allowlist on a v5 model", async ({ page }) => {
  await installMockApi(page, { v5Tts: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");

  // AI direction: mode toggle and the step-3 per-cast section.
  await page.locator(".project-menu").hover();
  await page.getByRole("button", { name: "AI演出" }).click();
  const direction = page.locator(".ai-direction-dialog");
  for (const label of ["表情タグ", "音タグ", "範囲タグ"]) await expect(direction.getByRole("button", { name: `${label}：追加。クリックで切り替え` })).toBeVisible();
  await expect(direction.getByRole("heading", { name: /キャストごとのタグ/ })).toBeVisible();
  const group = direction.getByRole("group", { name: "キャストごとのタグ" });
  await expect(group.getByRole("checkbox").first()).not.toBeChecked();
  await expect(direction.getByText("許可する表情EMOJI")).toHaveCount(0);
  await expect(direction.getByRole("button", { name: "全許可" })).toHaveCount(0);
  await expect(direction.getByRole("button", { name: "AI演出を反映" })).toBeEnabled();
  await direction.screenshot({ path: test.info().outputPath("ai-direction-tags.png") });
  await direction.getByRole("button", { name: "キャンセル", exact: true }).click();

  // AI draft: the cast settings row and the missing allowlist.
  await page.getByRole("button", { name: "AI台本" }).click();
  await page.getByRole("button", { name: /佐倉/ }).first().click();
  await expect(page.getByText("表情タグを使う")).toBeVisible();
  await expect(page.getByText("音タグを使う")).toBeVisible();
  await expect(page.getByText("範囲タグを使う")).toBeVisible();
  await expect(page.getByText("表情EMOJIを使う")).toHaveCount(0);
  await expect(page.getByText(/表情付けに利用する絵文字/)).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath("ai-draft-tags.png"), fullPage: true });

  // Script assistant: the same cast settings row.
  await page.getByRole("button", { name: "台本", exact: true }).first().click();
  const card = page.locator('[data-line-id="line-1"]');
  await card.hover();
  await card.getByRole("button", { name: "書き直す" }).click();
  const assistant = page.getByRole("dialog", { name: "AIで台本を編集" });
  await expect(assistant.getByText("表情タグを使う")).toBeVisible();
  await expect(assistant.getByText("音タグを使う")).toHaveCount(0);
  await expect(assistant.getByText("範囲タグを使う")).toHaveCount(0);
  await expect(assistant.getByText("表情EMOJIを使う")).toHaveCount(0);
  await expect(assistant.getByText(/表情付けに利用する絵文字/)).toHaveCount(0);
  await assistant.screenshot({ path: test.info().outputPath("script-assistant-tags.png") });
});
