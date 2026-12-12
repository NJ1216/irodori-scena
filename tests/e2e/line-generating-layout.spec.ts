import { expect, test } from "@playwright/test";
import { testToneWav } from "./audio-fixtures";
import { installMockApi } from "./mock-api";

test("generating the last script line keeps its row size and the script scroll position", async ({ page }) => {
  await installMockApi(page, { lineCount: 30 });
  await page.route("**/api/media/takes/**", (route) => route.fulfill({ body: testToneWav(5), contentType: "audio/wav" }));
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/lines/line-30/generate", async (route) => {
    await held;
    await route.fallback();
  });
  await page.goto("/");
  const canvas = page.locator(".script-canvas");
  const lastLine = page.locator('[data-line-id="line-30"]');
  await canvas.evaluate((element) => element.scrollTo({ top: element.scrollHeight }));
  await expect(lastLine).toBeInViewport();
  await lastLine.click();
  const measure = async () => ({
    header: await page.locator(".app-header").evaluate((element) => element.getBoundingClientRect().height),
    box: await lastLine.evaluate((element) => {
      const rect = element.getBoundingClientRect();
      return { height: rect.height, width: rect.width };
    }),
    scrollTop: await canvas.evaluate((element) => element.scrollTop),
    scrollHeight: await canvas.evaluate((element) => element.scrollHeight),
  });
  const before = await measure();
  await page.keyboard.press("Meta+Alt+r");
  await expect(lastLine).toHaveClass(/is-generating/);
  // The cancellable notice is the part of the generating state that used to resize the header.
  await expect(page.getByRole("button", { name: "生成をキャンセル" })).toBeVisible();
  const during = await measure();
  expect(during).toEqual(before);
  release();
  await expect(lastLine).not.toHaveClass(/is-generating/);
  await expect(lastLine).toHaveClass(/generated/);
  expect(await measure()).toEqual(before);
});
