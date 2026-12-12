import { expect, test, type Page } from "@playwright/test";
import { placeRawSelection, rawLineText, editor, collectSavedTexts, startWithText } from "./line-raw-text";

// "[sniffle][pause][yawning]" (25 code points; sound tags, as delivery tags are drawn as gold text) is drawn as one collapsed chip.
const LINE = "あ[sniffle][pause][yawning]い";

/** Starts a v5 line and collects every saved text of line 1 (the PATCH payloads). */
async function startWith(page: Page, text: string) {
  const saved = collectSavedTexts(page);
  await startWithText(page, text);
  await expect(editor(page).locator(".line-chip")).toHaveCount(1);
  return saved;
}

async function expectSaved(page: Page, saved: string[], expected: string) {
  await expect.poll(() => rawLineText(editor(page))).toBe(expected);
  await page.keyboard.press("Enter");
  await expect.poll(() => saved.at(-1)).toBe(expected);
}

test("Backspace after a collapsed chain removes its last tag only", async ({ page }) => {
  const saved = await startWith(page, LINE);
  await placeRawSelection(editor(page), 26);
  await page.keyboard.press("Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ[sniffle][pause]い");
  await expectSaved(page, saved, "あ[sniffle][pause]い");
});

test("Delete before a collapsed chain removes its first tag only", async ({ page }) => {
  const saved = await startWith(page, LINE);
  await placeRawSelection(editor(page), 1);
  await page.keyboard.press("Delete");
  await expectSaved(page, saved, "あ[pause][yawning]い");
});

test("each key press is one undo step", async ({ page }) => {
  const saved = await startWith(page, LINE);
  await placeRawSelection(editor(page), 26);
  await page.keyboard.press("Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ[sniffle][pause]い");
  await page.keyboard.press("Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ[sniffle]い");
  await page.keyboard.press("ControlOrMeta+Z");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ[sniffle][pause]い");
  await page.keyboard.press("ControlOrMeta+Z");
  await expectSaved(page, saved, LINE);
});

test("a selection over the whole collapsed chain still removes all of it", async ({ page }) => {
  const saved = await startWith(page, LINE);
  await placeRawSelection(editor(page), 1, 26);
  await page.keyboard.press("Backspace");
  await expectSaved(page, saved, "あい");
});
