import { expect, test, type Page } from "@playwright/test";
import { placeRawSelection, rawLineText, editor, collectSavedTexts, startWithText } from "./line-raw-text";

/** Starts a v5 line with `text` and collects every saved text of line 1 (the PATCH payloads). */
async function startWith(page: Page, text: string) {
  const saved = collectSavedTexts(page);
  await startWithText(page, text);
  return saved;
}

const paste = (page: Page, text: string) =>
  editor(page).evaluate((root, value) => {
    const data = new DataTransfer();
    data.setData("text/plain", value);
    root.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
  }, text);

async function expectStored(page: Page, saved: string[], expected: string) {
  await expect.poll(() => rawLineText(editor(page))).toBe(expected);
  expect(await editor(page).evaluate((node) => node.textContent?.includes("\n"))).toBe(false);
  await page.keyboard.press("Enter");
  await expect.poll(() => saved.at(-1)).toBe(expected);
}

test("pasting over a selection that starts at a leading chip stores exactly the pasted text", async ({ page }) => {
  const saved = await startWith(page, "[shy]あ[calm]い");
  await placeRawSelection(editor(page), 0, 6);
  await paste(page, "Z");
  await expectStored(page, saved, "Z[calm]い");
});

test("pasting over a line that is only a chip", async ({ page }) => {
  const saved = await startWith(page, "[shy]");
  await page.keyboard.press("ControlOrMeta+A");
  await paste(page, "Z");
  await expectStored(page, saved, "Z");
});

for (const [name, text, caret, pasted, expected] of [
  ["before a leading chip", "[shy]あい", 0, "Q", "Q[shy]あい"],
  ["after a chip", "あ[shy]い", 6, "Q", "あ[shy]Qい"],
  ["before a chip", "あ[shy]い", 1, "Q", "あQ[shy]い"],
  ["far from any chip", "[shy]あいうえお", 8, "Q", "[shy]あいうQえお"],
] as const) {
  test(`pasting ${name} keeps the stored text exact`, async ({ page }) => {
    const saved = await startWith(page, text);
    await placeRawSelection(editor(page), caret);
    await paste(page, pasted);
    await expectStored(page, saved, expected);
  });
}

test("one undo restores the text a paste over a chip replaced", async ({ page }) => {
  const saved = await startWith(page, "あ[shy]い[calm]う");
  await placeRawSelection(editor(page), 0, 7);
  await paste(page, "Z");
  await expect.poll(() => rawLineText(editor(page))).toBe("Z[calm]う");
  await page.keyboard.press("ControlOrMeta+Z");
  await expectStored(page, saved, "あ[shy]い[calm]う");
});

for (const [name, pasted] of [
  ["CRLF", "A\r\nB"],
  ["a lone CR", "A\rB"],
] as const) {
  test(`pasting ${name} over a selection that touches a chip stores a single newline`, async ({ page }) => {
    const saved = await startWith(page, "[shy]あい");
    await placeRawSelection(editor(page), 0, 6);
    await paste(page, pasted);
    await expect.poll(() => rawLineText(editor(page))).toBe("A\nBい");
    await page.keyboard.press("Escape");
    await editor(page).blur();
    await expect.poll(() => saved.at(-1)).toBe("A\nBい");
  });
}
