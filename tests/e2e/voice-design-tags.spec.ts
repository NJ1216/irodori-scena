import { expect, test } from "@playwright/test";
import { installMockApi } from "./mock-api";

test("Voice Design shows the tag inserter, the tag emotion lines and the voice scale label on a v5 model", async ({ page }) => {
  await installMockApi(page, { v5Tts: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await page.getByRole("button", { name: "キャスト", exact: true }).click();
  await page.getByRole("button", { name: /声をつくる/ }).click();
  const dialog = page.getByRole("dialog", { name: "声の候補をつくる" });
  await expect(dialog.getByText("表情タグを挿入")).toBeVisible();
  await expect(dialog.getByText("表情EMOJIを挿入")).toHaveCount(0);
  await expect(dialog.getByText("voiceCaptionCfg")).toBeVisible();

  const audition = dialog.getByRole("textbox", { name: "基準用の試聴台詞" });
  await audition.fill("こんにちは");
  await audition.evaluate((element: HTMLTextAreaElement) => element.setSelectionRange(2, 2));
  await dialog.getByText("表情タグを挿入").click();
  await dialog.getByRole("button", { name: "落ち着いて" }).click();
  await expect(audition).toHaveValue("こん[calm]にちは");
  await expect(dialog.locator(".expression-tag-palette")).toBeVisible();
  await dialog.screenshot({ path: test.info().outputPath("voice-design-tags.png") });
});
