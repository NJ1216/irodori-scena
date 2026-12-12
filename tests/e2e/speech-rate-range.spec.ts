import { expect, test, type Page } from "@playwright/test";
import { installMockApi } from "./mock-api";

// 話速 follows the selected model's range (v4.1 0.7-1.35, v5 0.5-2.0; v5 support design, section 9).
// The line input keeps a typed draft and reports an out-of-range value at commit without rewriting it.

async function shot(page: Page, name: string) {
  await page
    .locator(".line-card")
    .first()
    .screenshot({ path: test.info().outputPath(`${name}.png`) });
}

test("v4.1 limits the line 話速 to 0.7-1.35 and keeps a stored value outside it", async ({ page }) => {
  await installMockApi(page, { registeredTts: true, firstLine: { speechRate: 1.8 } });
  await page.goto("/");
  const rate = page.getByLabel("発話行ごとの話速").first();
  await expect(rate).toHaveAttribute("min", "0.7");
  await expect(rate).toHaveAttribute("max", "1.35");
  await expect(page.getByLabel("共通の話速（スライダー）")).toHaveAttribute("max", "1.35");
  await expect(rate).toHaveValue("1.8"); // the stored value is shown as stored, never rewritten on load
  await shot(page, "v41-stored-outside");

  await rate.fill("1.6");
  await rate.press("Enter");
  await expect(rate).toHaveAttribute("aria-invalid", "true");
  await expect(rate).toHaveValue("1.6"); // the draft stays for correction
  await expect(rate).toHaveAttribute("title", "値は0.7〜1.35の範囲で入力してください。");
  await shot(page, "v41-out-of-range-error");

  await rate.fill("1.3");
  await rate.press("Enter");
  await expect(rate).toHaveAttribute("aria-invalid", "false");
  await rate.focus();
  await rate.press("ArrowUp");
  await rate.press("ArrowUp");
  await expect(rate).toHaveValue("1.35");
  await rate.press("Enter");
  await expect(rate).toHaveAttribute("aria-invalid", "false");
  await expect(rate).toHaveValue("1.35");

  await rate.fill("1.8"); // an out-of-range value is never snapped by a step away from the range
  await rate.press("ArrowUp");
  await expect(rate).toHaveValue("1.8");
});

test("an unknown engine restricts nothing beyond the stored range", async ({ page }) => {
  await installMockApi(page, { firstLine: { speechRate: 1.8 } }); // no model selected: no capabilities
  await page.goto("/");
  const rate = page.getByLabel("発話行ごとの話速").first();
  await expect(rate).toHaveAttribute("max", "2");
  await rate.focus();
  await rate.press("ArrowUp");
  await expect(rate).toHaveValue("1.85");
});

test("v5 keeps the line 話速 range 0.5-2.0", async ({ page }) => {
  await installMockApi(page, { v5Tts: true });
  await page.goto("/");
  const rate = page.getByLabel("発話行ごとの話速").first();
  await expect(rate).toHaveAttribute("max", "2");
  await rate.fill("1.6");
  await rate.press("Enter");
  await expect(rate).toHaveAttribute("aria-invalid", "false");
  await expect(rate).toHaveValue("1.6");
  await shot(page, "v5-accepts-1.6");
});
