import { expect, test, type Page } from "@playwright/test";
import { placeRawSelection, rawLineText, editor, startWithText } from "./line-raw-text";

async function wrapFromPalette(page: Page, label: string) {
  await page.getByRole("navigation", { name: "アプリケーションメニュー" }).getByRole("button", { name: "表情パレット", exact: true }).hover();
  const palette = page.getByTestId("expression-tag-palette");
  await expect(palette).toBeVisible();
  await palette.getByRole("tab", { name: "範囲" }).click();
  await palette.getByRole("button", { name: label }).click();
}

test("wrapping a selection from the palette draws a band under the lower part of the text", async ({ page }) => {
  await startWithText(page, "あいうえお");
  await placeRawSelection(editor(page), 1, 4);
  await wrapFromPalette(page, "ささやき");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ<whisper>いうえ</whisper>お");
  const band = editor(page).locator(".scope-band");
  await expect(band).toHaveCount(1);
  await expect(band).toHaveText("いうえ");
  const box = (await band.boundingBox())!;
  expect(box.width).toBeGreaterThan(20);
  const lineHeight = await band.evaluate((node) => parseFloat(getComputedStyle(node).lineHeight));
  expect(box.height).toBeGreaterThan(0);
  expect(box.height).toBeLessThanOrEqual(lineHeight + 1);
  const paint = await band.evaluate((node) => {
    const style = getComputedStyle(node);
    return { image: style.backgroundImage, color: style.color };
  });
  // The painted stripe starts at 60% of the band box and ends at 96%: the lower part of the text line.
  expect(paint.image).toMatch(/linear-gradient\([^)]*\) 60%/);
  expect(paint.image).toContain("96%");
  await band.hover();
  await expect(page.getByRole("tooltip")).toHaveText("ささやき  whisper");
});

test("the seven scope styles on one line", async ({ page }) => {
  const text = "<whisper>ささやき</whisper> <soft>静かに</soft> <slow>ゆっくり</slow> <fast>速く</fast> <forceful>声を張って</forceful> <emphasis>強調して</emphasis> <stress>強く</stress>";
  await startWithText(page, text);
  await editor(page).evaluate((node) => (node as HTMLElement).blur());
  await expect(editor(page).locator(".scope-band")).toHaveCount(7);
  // Japanese fonts have no italic face: the slant only appears when synthesized style is allowed on the fast band.
  const fast = editor(page).locator('.scope-band[data-scope="fast"]');
  expect(await fast.evaluate((node) => ({ style: getComputedStyle(node).fontStyle, synthesis: getComputedStyle(node).fontSynthesisStyle }))).toEqual({ style: "italic", synthesis: "auto" });
  await expect(editor(page)).toHaveScreenshot("expression-bands-seven-styles.png", { animations: "disabled", caret: "hide" });
});

test("a band across a Shift+Enter newline stays one raw text", async ({ page }) => {
  await startWithText(page, "<fast>あい</fast>");
  await placeRawSelection(editor(page), 7, 7);
  await page.keyboard.press("Shift+Enter");
  await expect.poll(() => rawLineText(editor(page))).toBe("<fast>あ\nい</fast>");
  await expect(editor(page).locator(".scope-band").first()).toContainText("あ");
});

async function edit(page: Page, text: string, from: number, to: number, key: string) {
  await startWithText(page, text);
  await placeRawSelection(editor(page), from, to);
  await page.keyboard.press(key);
}

const WHISPER = "<whisper>あい</whisper>"; // 9 + 2 + 10 = 21 code points

test("Backspace after the closing marker removes the whole marker, and one undo restores it", async ({ page }) => {
  await edit(page, WHISPER, 21, 21, "Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("<whisper>あい");
  await page.keyboard.press("ControlOrMeta+z");
  await expect.poll(() => rawLineText(editor(page))).toBe(WHISPER);
});

test("Delete before the opening marker of a line that starts with it", async ({ page }) => {
  await edit(page, WHISPER, 0, 0, "Delete");
  await expect.poll(() => rawLineText(editor(page))).toBe("あい</whisper>");
});

test("Backspace after the opening marker removes only that marker", async ({ page }) => {
  await edit(page, WHISPER, 9, 9, "Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("あい</whisper>");
  await expect(editor(page).locator(".scope-band")).toHaveCount(0);
});

test("Backspace on text just inside the band end keeps both markers", async ({ page }) => {
  await edit(page, WHISPER, 11, 11, "Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("<whisper>あ</whisper>");
});

test("typing at the line end after a closing marker keeps the stored text free of newlines", async ({ page }) => {
  await edit(page, WHISPER, 21, 21, "x");
  await expect.poll(() => rawLineText(editor(page))).toBe(WHISPER + "x");
});

test("typing at the line start before an opening marker", async ({ page }) => {
  await edit(page, WHISPER, 0, 0, "x");
  await expect.poll(() => rawLineText(editor(page))).toBe("x" + WHISPER);
});

test("overwriting a selection that spans a marker", async ({ page }) => {
  await edit(page, WHISPER, 0, 10, "Q");
  await expect.poll(() => rawLineText(editor(page))).toBe("Qい</whisper>");
});

test("typing in an empty scope pair keeps the text", async ({ page }) => {
  await edit(page, "<soft></soft>", 6, 6, "x");
  await expect.poll(() => rawLineText(editor(page))).toBe("<soft>x</soft>");
});

async function compose(page: Page, text: string, from: number, to: number, committed = "か") {
  await startWithText(page, text);
  await placeRawSelection(editor(page), from, to);
  const session = await page.context().newCDPSession(page);
  await session.send("Input.imeSetComposition", { text: committed, selectionStart: committed.length, selectionEnd: committed.length });
  await session.send("Input.insertText", { text: committed });
}

test("IME next to and across markers stores the committed text only", async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "IME composition is driven through the Chromium DevTools protocol");
  await compose(page, WHISPER, 21, 21);
  await expect.poll(() => rawLineText(editor(page))).toBe(WHISPER + "か");
  await compose(page, WHISPER, 0, 0);
  await expect.poll(() => rawLineText(editor(page))).toBe("か" + WHISPER);
  await compose(page, WHISPER, 9, 9);
  await expect.poll(() => rawLineText(editor(page))).toBe("<whisper>かあい</whisper>");
  await compose(page, WHISPER, 0, 10);
  await expect.poll(() => rawLineText(editor(page))).toBe("かい</whisper>");
  await page.keyboard.press("ControlOrMeta+z");
  await expect.poll(() => rawLineText(editor(page))).toBe(WHISPER);
});
