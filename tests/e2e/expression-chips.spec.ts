import { expect, test, type Page } from "@playwright/test";
import { rawLineText, editor } from "./line-raw-text";
import { installMockApi } from "./mock-api";

const palette = (page: Page) => page.getByTestId("expression-tag-palette");

async function startV5(page: Page, text = "こんにちは") {
  await installMockApi(page, { v5Tts: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await editor(page).click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type(text);
}

async function insertFromPalette(page: Page, tab: string, label: string) {
  await page.getByRole("navigation", { name: "アプリケーションメニュー" }).getByRole("button", { name: "表情パレット", exact: true }).hover();
  await expect(palette(page)).toBeVisible();
  await palette(page).getByRole("tab", { name: tab }).click();
  await palette(page).getByRole("button", { name: label }).click();
}

test("a tag inserted from the palette shows as a chip, hovers its tag, and Backspace removes it as one unit", async ({ page }) => {
  await startV5(page);
  await editor(page).evaluate((element) => {
    const range = document.createRange();
    range.setStart(element.firstChild!, 0);
    range.collapse(true);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
  });
  await insertFromPalette(page, "音", "くすくす笑う");
  const chip = editor(page).locator(".line-chip");
  await expect(chip).toHaveCount(1);
  await expect(chip).toHaveAttribute("data-raw", "[soft breathy giggle]");
  await expect(chip).toContainText("くすくす笑う");
  await chip.hover();
  await expect(page.getByRole("tooltip")).toHaveText("くすくす笑う  soft breathy giggle");
  await editor(page).focus();
  await chip.evaluate((element) => {
    const range = document.createRange();
    range.setStartAfter(element);
    range.collapse(true);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
  });
  await page.keyboard.press("Backspace");
  await expect(editor(page).locator(".line-chip")).toHaveCount(0);
  await expect.poll(() => rawLineText(editor(page))).toBe("こんにちは");
});
