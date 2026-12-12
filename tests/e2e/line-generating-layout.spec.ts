import { expect, test, type Page } from "@playwright/test";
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

/** RGB of one CSS pixel of the page, read back from a real screenshot so it reflects what the engine painted. */
async function screenPixel(page: Page, x: number, y: number): Promise<number[]> {
  const png = await page.screenshot({ clip: { x, y, width: 1, height: 1 }, scale: "css" });
  return page.evaluate(async (data) => {
    const image = new Image();
    image.src = `data:image/png;base64,${data}`;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const context = canvas.getContext("2d")!;
    context.drawImage(image, 0, 0);
    return Array.from(context.getImageData(0, 0, 1, 1).data.slice(0, 3));
  }, png.toString("base64"));
}

test("a generating card's teal frame runs unbroken past the line settings row", async ({ page }, testInfo) => {
  await installMockApi(page, { lineCount: 3 });
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/lines/line-1/generate", async (route) => {
    await held;
    await route.fallback();
  });
  await page.goto("/");
  const line = page.locator('[data-line-id="line-1"]');
  await line.click();
  await page.keyboard.press("Meta+Alt+r");
  await expect(line).toHaveClass(/is-generating/);
  await page.mouse.move(0, 0);
  await line.screenshot({ path: testInfo.outputPath("generating-card.png") });
  const card = (await line.boundingBox())!;
  const meta = (await line.locator(".line-meta").boundingBox())!;
  // The settings row has its own background and spans the card's inner width. The frame's second pixel must be
  // painted over it, as it was with the 2px border, or the row reads as a separate band (owner, 2026-12-12 JST).
  const rowY = Math.round(meta.y + meta.height / 2);
  const headY = Math.round(card.y + 40);
  for (const x of [Math.floor(card.x) + 1, Math.ceil(card.x + card.width) - 2]) {
    const frame = await screenPixel(page, x, headY);
    const row = await screenPixel(page, x, rowY);
    row.forEach((channel, index) => expect(Math.abs(channel - frame[index]), `x=${x} row ${row} frame ${frame}`).toBeLessThanOrEqual(12));
  }
  // The clicked card is selected, so its blue focus ring (#005fcc) is still drawn one pixel outside the frame.
  await expect(line).toHaveClass(/is-selected|is-focused/);
  for (const x of [Math.floor(card.x) - 1, Math.ceil(card.x + card.width)]) {
    const ring = await screenPixel(page, x, rowY);
    [0, 95, 204].forEach((channel, index) => expect(Math.abs(ring[index] - channel), `focus ring at x=${x}: ${ring}`).toBeLessThanOrEqual(40));
  }
  release();
});
