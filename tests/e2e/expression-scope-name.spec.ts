import { expect, test, type Page } from "@playwright/test";
import { rawLineText, editor, startWithText } from "./line-raw-text";
import { installMockApi } from "./mock-api";

const tag = (page: Page) => page.locator(".scope-name");

/** A real click inside the band, as a user would place the caret (a programmatic selection does not count as a caret move after typing). */
const clickBand = (page: Page, scope = "soft") => editor(page).locator(`.scope-band[data-scope="${scope}"]`).click();

test("the tag shows the scope name above the band start, never over the caret line, and keeps focus in the editor", async ({ page }) => {
  await startWithText(page, "あ<soft>いうえ</soft>お");
  await clickBand(page);
  await expect(tag(page)).toBeVisible();
  await expect(tag(page).getByRole("button", { name: "静かに" })).toBeVisible();
  const box = (await tag(page).boundingBox())!;
  const first = await editor(page)
    .locator(".scope-band")
    .evaluate((node) => node.getClientRects()[0].y);
  expect(box.y + box.height).toBeLessThanOrEqual(first + 1);
  const before = await editor(page).boundingBox();
  await tag(page).getByRole("button", { name: "静かに" }).click();
  await expect(page.getByRole("menu")).toBeVisible();
  expect(await editor(page).evaluate((node) => node === document.activeElement)).toBe(true);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  expect(await editor(page).boundingBox()).toEqual(before);
});

test("the tag is absent outside bands, hides while typing and returns with an arrow key", async ({ page }) => {
  await startWithText(page, "あ<soft>いうえ</soft>お");
  await page.keyboard.press("Home");
  await expect(tag(page)).toHaveCount(0);
  await clickBand(page);
  await expect(tag(page)).toBeVisible();
  await page.keyboard.type("X");
  await expect(tag(page)).toHaveCount(0);
  await expect.poll(() => rawLineText(editor(page))).toMatch(/^あ<soft>.*X.*<\/soft>お$/);
  await page.keyboard.press("ArrowLeft");
  await expect(tag(page)).toBeVisible();
});

test("the close mark removes both markers in one undo step", async ({ page }) => {
  await startWithText(page, "あ<soft>いうえ</soft>お");
  await clickBand(page);
  await tag(page).getByRole("button", { name: "範囲を解除" }).click();
  await expect.poll(() => rawLineText(editor(page))).toBe("あいうえお");
  await expect(tag(page)).toHaveCount(0);
  await page.keyboard.press("ControlOrMeta+Z");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ<soft>いうえ</soft>お");
  await page.keyboard.press("ControlOrMeta+Shift+Z");
  await expect.poll(() => rawLineText(editor(page))).toBe("あいうえお");
});

test("the menu changes both markers in one undo step and the tag follows the new name", async ({ page }) => {
  await startWithText(page, "あ<soft>い[calm]うえ</soft>お");
  await clickBand(page);
  await tag(page).getByRole("button", { name: "静かに" }).click();
  await expect(page.getByRole("menuitemradio", { name: "静かに" })).toBeDisabled();
  await page.getByRole("menuitemradio", { name: "ささやき" }).click();
  await expect.poll(() => rawLineText(editor(page))).toBe("あ<whisper>い[calm]うえ</whisper>お");
  await expect(tag(page).getByRole("button", { name: "ささやき" })).toBeVisible();
  await page.keyboard.press("ControlOrMeta+Z");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ<soft>い[calm]うえ</soft>お");
});

test("a scope that would nest the same effect is disabled in the menu and nothing changes", async ({ page }) => {
  await startWithText(page, "<soft>あ<slow>い</slow>う</soft>");
  await clickBand(page, "slow");
  await tag(page).getByRole("button", { name: "ゆっくり" }).click();
  const same = page.getByRole("menuitemradio", { name: "静かに" });
  await expect(same).toBeDisabled();
  await same.click({ force: true });
  await expect.poll(() => rawLineText(editor(page))).toBe("<soft>あ<slow>い</slow>う</soft>");
});

test("a plain click on a band only places the caret and the stored text does not change", async ({ page }) => {
  await startWithText(page, "あ<soft>いうえ</soft>お");
  await editor(page).locator(".scope-band").click();
  await expect(tag(page)).toBeVisible();
  await expect.poll(() => rawLineText(editor(page))).toBe("あ<soft>いうえ</soft>お");
});

test("typing then clicking at the same caret position brings the tag back", async ({ page }) => {
  await startWithText(page, "あ<soft>いうえ</soft>お");
  await clickBand(page);
  await page.keyboard.type("X");
  await expect(tag(page)).toHaveCount(0);
  const caret = await editor(page).evaluate(() => {
    const rect = window.getSelection()!.getRangeAt(0).getClientRects()[0];
    return { x: rect.left, y: rect.top + rect.height / 2 };
  });
  await page.mouse.click(caret.x, caret.y);
  await expect(tag(page)).toBeVisible();
});

test("the band hover text never covers the tag", async ({ page }) => {
  await startWithText(page, "あ<soft>いうえ</soft>お");
  await clickBand(page);
  await expect(tag(page)).toBeVisible();
  await page.waitForTimeout(1200);
  await expect(page.locator(".quick-tooltip")).toHaveCount(0);
  await expect(tag(page)).toBeVisible();
});

test("a tag near the sticky header goes below instead of under it", async ({ page }) => {
  await startWithText(page, "あ<soft>いうえ</soft>お");
  await page.setViewportSize({ width: 1280, height: 420 });
  const headerBottom = await page.locator(".app-header").evaluate((node) => node.getBoundingClientRect().bottom);
  // Scroll the script area so the band starts just under the header: there is no room above it for the tag.
  await editor(page).evaluate((node, bottom) => {
    const band = node.querySelector(".scope-band")!;
    let scroller: HTMLElement | null = node.parentElement;
    while (scroller && !(scroller.scrollHeight > scroller.clientHeight && /auto|scroll/.test(getComputedStyle(scroller).overflowY))) scroller = scroller.parentElement;
    (scroller ?? document.scrollingElement)?.scrollBy(0, band.getBoundingClientRect().top - bottom - 4);
  }, headerBottom);
  const bandBox = (await editor(page).locator(".scope-band").boundingBox())!;
  expect(bandBox.y).toBeLessThan(headerBottom + 8);
  await clickBand(page);
  await expect(tag(page)).toBeVisible();
  const box = (await tag(page).boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(headerBottom - 1);
  await tag(page).getByRole("button", { name: "範囲を解除" }).click();
  await expect.poll(() => rawLineText(editor(page))).toBe("あいうえお");
});

for (const width of [640, 1280]) {
  test(`a band that wraps keeps the tag at its first character, unsqueezed and on screen at ${width}px`, async ({ page }) => {
    await installMockApi(page, { v5Tts: true });
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    await editor(page).click();
    await page.keyboard.press("ControlOrMeta+A");
    const text = `${"あ".repeat(23)}<soft>${"い".repeat(60)}</soft>お`;
    await page.keyboard.type(text);
    await expect.poll(() => rawLineText(editor(page))).toBe(text);
    await clickBand(page);
    await expect(tag(page)).toBeVisible();
    const box = (await tag(page).boundingBox())!;
    const first = await editor(page)
      .locator(".scope-band")
      .evaluate((node) => {
        const rect = node.getClientRects()[0];
        return { x: rect.x, y: rect.y, width: rect.width };
      });
    expect(box.height).toBeLessThan(30);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x).toBeLessThanOrEqual(first.x + first.width);
    expect(box.y + box.height).toBeLessThanOrEqual(first.y + 1);
    await expect(tag(page).getByRole("button", { name: "範囲を解除" })).toBeVisible();
  });
}
