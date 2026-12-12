import { expect, test, type Page } from "@playwright/test";
import { editor, placeRawSelection, rawLineText } from "./line-raw-text";
import { installMockApi } from "./mock-api";

const palette = (page: Page) => page.getByTestId("expression-tag-palette");
const selectedText = (page: Page) => page.evaluate(() => window.getSelection()?.toString() ?? "");

async function openPalette(page: Page) {
  await page.getByRole("navigation", { name: "アプリケーションメニュー" }).getByRole("button", { name: "表情パレット", exact: true }).hover();
  await expect(palette(page)).toBeVisible();
}

async function startV5(page: Page, text = "こんにちは、今日はいい天気ですね") {
  await installMockApi(page, { v5Tts: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await editor(page).click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type(text);
}

const tab = (page: Page, name: string) => palette(page).getByRole("tab", { name }).click();
const chip = (page: Page, name: string) => palette(page).getByRole("button", { name, exact: true }).first();

test("scopes applied one after another keep the same range selected", async ({ page }) => {
  await startV5(page);
  await placeRawSelection(editor(page), 0, 5);
  await openPalette(page);
  await tab(page, "範囲");
  await chip(page, "ささやき").click();
  expect(await selectedText(page)).toBe("こんにちは");
  await chip(page, "ゆっくり").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("<whisper><slow>こんにちは</slow></whisper>、今日はいい天気ですね");
  expect(await selectedText(page)).toBe("こんにちは");
});

test("delivery tags go in at the range start, keep the selected text, and leave the range selected", async ({ page }) => {
  await startV5(page);
  await placeRawSelection(editor(page), 0, 5);
  await openPalette(page);
  await chip(page, "落ち着いて").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm]こんにちは、今日はいい天気ですね");
  expect(await selectedText(page)).toBe("こんにちは");
  await chip(page, "棒読み").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm][deadpan]こんにちは、今日はいい天気ですね");
  expect(await selectedText(page)).toBe("こんにちは");
});

test("a range that holds tags is never overwritten by an inserted tag", async ({ page }) => {
  await startV5(page, "あ[calm][deadpan]い");
  await placeRawSelection(editor(page), 1, 16);
  await openPalette(page);
  await chip(page, "楽しく").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("あ[cheerful][calm][deadpan]い");
});

test("the same tag at a position that already holds it is not added again and the others stay", async ({ page }) => {
  await startV5(page);
  await placeRawSelection(editor(page), 2, 2);
  await openPalette(page);
  await chip(page, "落ち着いて").click();
  await chip(page, "棒読み").click();
  await chip(page, "落ち着いて").click();
  await chip(page, "棒読み").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("こん[calm][deadpan]にちは、今日はいい天気ですね");
  await placeRawSelection(editor(page), 31, 31);
  await chip(page, "落ち着いて").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("こん[calm][deadpan]にちは、今日はいい天気ですね[calm]");
});

test("Enter on a keyboard-focused chip applies a tag to the remembered range and keeps it selected", async ({ page }) => {
  await startV5(page);
  await placeRawSelection(editor(page), 0, 5);
  await openPalette(page);
  await chip(page, "落ち着いて").focus();
  await page.keyboard.press("Enter");
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm]こんにちは、今日はいい天気ですね");
  expect(await selectedText(page)).toBe("こんにちは");
  await chip(page, "棒読み").focus();
  await page.keyboard.press("Enter");
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm][deadpan]こんにちは、今日はいい天気ですね");
});

async function startWithRuby(page: Page) {
  await startV5(page, "今日はいい天気");
  await placeRawSelection(editor(page), 0, 2);
  await page.keyboard.press("ControlOrMeta+R");
  await page.getByLabel("読み").fill("きょう");
  await page.getByLabel("読み").press("Enter");
  await expect(page.locator(".line-text-editor ruby")).toHaveCount(1);
  await editor(page).click();
}

test("a range that starts inside a ruby word puts the tag before the word and keeps the reading", async ({ page }) => {
  await startWithRuby(page);
  await placeRawSelection(editor(page), 1, 4);
  await openPalette(page);
  await chip(page, "落ち着いて").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm]今日はいい天気");
  await expect(page.locator(".line-text-editor rt")).toHaveText("きょう");
});

test("a caret inside a ruby word puts the tag after the word and keeps the reading", async ({ page }) => {
  await startWithRuby(page);
  await placeRawSelection(editor(page), 1, 1);
  await openPalette(page);
  await chip(page, "落ち着いて").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("今日[calm]はいい天気");
  await expect(page.locator(".line-text-editor rt")).toHaveText("きょう");
});

test("a scope marker between two copies does not defeat the duplicate rule", async ({ page }) => {
  await startV5(page);
  await placeRawSelection(editor(page), 0, 5);
  await openPalette(page);
  await chip(page, "落ち着いて").click();
  await tab(page, "範囲");
  await chip(page, "ささやき").click();
  await tab(page, "表情");
  await chip(page, "落ち着いて").click();
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm]<whisper>こんにちは</whisper>、今日はいい天気ですね");
});
