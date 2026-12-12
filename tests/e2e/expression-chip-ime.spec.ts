import { expect, test, type Page } from "@playwright/test";
import { placeRawSelection, rawLineText, editor, startWithText } from "./line-raw-text";

/** Composes and commits through the browser's real IME path (CDP), after selecting a raw range. */
async function compose(page: Page, text: string, from: number, to: number, committed = "か") {
  await startWithText(page, text);
  await placeRawSelection(editor(page), from, to);
  const session = await page.context().newCDPSession(page);
  await session.send("Input.imeSetComposition", { text: committed, selectionStart: committed.length, selectionEnd: committed.length });
  await session.send("Input.insertText", { text: committed });
}

async function expectUndoRestores(page: Page, original: string) {
  await page.keyboard.press("ControlOrMeta+z");
  await expect.poll(() => rawLineText(editor(page))).toBe(original);
}

test("IME replacing a selection that spans chips stores the committed text only", async ({ page }) => {
  const original = "あ[shy]い[calm][sleepy]う";
  await compose(page, original, 0, 7);
  await expect.poll(() => rawLineText(editor(page))).toBe("か[calm][sleepy]う");
  await expectUndoRestores(page, original);
  await page.keyboard.press("ControlOrMeta+Shift+z");
  await expect.poll(() => rawLineText(editor(page))).toBe("か[calm][sleepy]う");
  await page.keyboard.press("Enter");
  await expect.poll(() => rawLineText(editor(page))).toBe("か[calm][sleepy]う");
});

test("IME over a whole line made of a chip and text, and typing keeps working afterwards", async ({ page }) => {
  const original = "[shy]い";
  await compose(page, original, 0, 6);
  await expect.poll(() => rawLineText(editor(page))).toBe("か");
  await page.keyboard.type("x");
  await expect.poll(() => rawLineText(editor(page))).toBe("かx");
  await page.keyboard.press("ControlOrMeta+z");
  await page.keyboard.press("ControlOrMeta+z");
  await expect.poll(() => rawLineText(editor(page))).toBe(original);
});

test("IME at a caret before and after a chip", async ({ page }) => {
  const original = "あ[shy]い";
  await compose(page, original, 1, 1);
  await expect.poll(() => rawLineText(editor(page))).toBe("あか[shy]い");
  await expectUndoRestores(page, original);
  await compose(page, original, 6, 6);
  await expect.poll(() => rawLineText(editor(page))).toBe("あ[shy]かい");
  await expectUndoRestores(page, original);
});

test("IME inside plain text far from a chip still works", async ({ page }) => {
  const original = "あいうえお[shy]";
  await compose(page, original, 2, 2);
  await expect.poll(() => rawLineText(editor(page))).toBe("あいかうえお[shy]");
  await expectUndoRestores(page, original);
});
