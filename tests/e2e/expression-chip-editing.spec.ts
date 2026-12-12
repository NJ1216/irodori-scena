import { expect, test, type Page } from "@playwright/test";
import { placeRawSelection, rawLineText, editor, startWithText } from "./line-raw-text";

async function edit(page: Page, text: string, from: number, to: number, key: string) {
  await startWithText(page, text);
  await placeRawSelection(editor(page), from, to);
  await page.keyboard.press(key);
}

test("Backspace on the text before a chip keeps the stored text free of newlines", async ({ page }) => {
  await edit(page, "あ[calm]う", 1, 1, "Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm]う");
});

test("Delete from the start of a line that begins with text before a chip", async ({ page }) => {
  await edit(page, "あ[calm]う", 0, 0, "Delete");
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm]う");
});

test("Backspace on the text before a trailing chip", async ({ page }) => {
  await edit(page, "う[calm]", 1, 1, "Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm]");
});

test("deleting a selection that spans a chip and leaves a chip first", async ({ page }) => {
  await edit(page, "あ[shy]い[calm][sleepy]う", 0, 7, "Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm][sleepy]う");
});

test("Delete over the same selection", async ({ page }) => {
  await edit(page, "あ[shy]い[calm][sleepy]う", 0, 7, "Delete");
  await expect.poll(() => rawLineText(editor(page))).toBe("[calm][sleepy]う");
});

test("typing over a selection that spans a chip", async ({ page }) => {
  await edit(page, "あ[shy]い[calm][sleepy]う", 0, 7, "Q");
  await expect.poll(() => rawLineText(editor(page))).toBe("Q[calm][sleepy]う");
});

test("Shift+Enter still inserts a real newline next to a chip", async ({ page }) => {
  await edit(page, "あ[shy]い", 1, 1, "Shift+Enter");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ\n[shy]い");
  await placeRawSelection(editor(page), 7, 7);
  await page.keyboard.press("Shift+Enter");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ\n[shy]\nい");
});
