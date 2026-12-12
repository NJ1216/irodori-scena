import { expect, test, type Page } from "@playwright/test";
import { placeRawSelection, rawLineText, editor } from "./line-raw-text";
import { installMockApi } from "./mock-api";

const palette = (page: Page) => page.getByTestId("expression-tag-palette");

async function openPalette(page: Page) {
  await page.getByRole("navigation", { name: "アプリケーションメニュー" }).getByRole("button", { name: "表情パレット", exact: true }).hover();
  await expect(palette(page)).toBeVisible();
}

async function startV5(page: Page, text = "こんにちは、今日はいい天気ですね") {
  await installMockApi(page, { v5Tts: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  const line = editor(page);
  await line.click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type(text);
}

async function selectRange(page: Page, from: number, to: number) {
  await editor(page).evaluate(
    (element, [start, end]) => {
      const node = element.firstChild!;
      const range = document.createRange();
      range.setStart(node, start);
      range.setEnd(node, end);
      const selection = window.getSelection()!;
      selection.removeAllRanges();
      selection.addRange(range);
    },
    [from, to],
  );
}

test("v5 selection shows the tag palette and inserts a tag at the caret", async ({ page }) => {
  await startV5(page);
  await selectRange(page, 1, 1);
  await openPalette(page);
  await expect(page.getByLabel("表情パレットメニュー")).toHaveAttribute("data-expression-control", "tags");
  await expect(page.locator(".emoji-palette")).toHaveCount(0);
  await palette(page).getByRole("tab", { name: "音" }).click();
  await palette(page).getByRole("button", { name: "くすくす笑う" }).click();
  await expect.poll(() => rawLineText(editor(page))).toBe("こ[soft breathy giggle]んにちは、今日はいい天気ですね");
});

test("a scope wraps the selection, and a second identical scope is refused with a toast", async ({ page }) => {
  await startV5(page);
  await selectRange(page, 0, 5);
  await openPalette(page);
  await palette(page).getByRole("tab", { name: "範囲" }).click();
  await palette(page).getByRole("button", { name: "ささやき" }).click();
  await expect.poll(() => rawLineText(editor(page))).toBe("<whisper>こんにちは</whisper>、今日はいい天気ですね");
  await placeRawSelection(editor(page), 9, 11);
  await palette(page).getByRole("button", { name: "ささやき" }).click();
  await expect.poll(() => rawLineText(editor(page))).toBe("<whisper>こんにちは</whisper>、今日はいい天気ですね");
  await expect(page.getByRole("status").filter({ hasText: "同じ効果は重ねて使えません" })).toBeVisible();
});

test("wrapping a range that contains ruby keeps the reading, and one undo restores it", async ({ page }) => {
  await startV5(page, "今日はいい天気");
  await selectRange(page, 0, 2);
  await page.keyboard.press("ControlOrMeta+R");
  await page.getByLabel("読み").fill("きょう");
  await page.getByLabel("読み").press("Enter");
  await expect(page.locator(".line-text-editor ruby")).toHaveCount(1);
  await editor(page).click();
  await editor(page).evaluate((element) => {
    const range = document.createRange();
    range.selectNodeContents(element);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
  });
  await openPalette(page);
  await palette(page).getByRole("tab", { name: "範囲" }).click();
  await palette(page).getByRole("button", { name: "ささやき" }).click();
  await expect.poll(() => rawLineText(editor(page))).toContain("<whisper>");
  await expect(page.locator(".line-text-editor ruby")).toHaveCount(1);
  await expect(page.locator(".line-text-editor rt")).toHaveText("きょう");
  await editor(page).focus();
  await page.keyboard.press("ControlOrMeta+Z");
  await expect.poll(() => rawLineText(editor(page))).not.toContain("<whisper>");
  await expect(page.locator(".line-text-editor ruby")).toHaveCount(1);
});

test("search inserts at the remembered caret and the tab bar never moves", async ({ page }) => {
  await startV5(page);
  await selectRange(page, 0, 0);
  await openPalette(page);
  const tabs = palette(page).getByRole("tablist");
  const y = (await tabs.boundingBox())!.y;
  const heights: number[] = [];
  for (const name of ["音", "範囲", "表情"]) {
    await palette(page).getByRole("tab", { name }).click();
    expect((await tabs.boundingBox())!.y).toBe(y);
    heights.push((await palette(page).boundingBox())!.height);
  }
  expect(new Set(heights).size).toBe(3);
  await palette(page).getByRole("searchbox").fill("fearful");
  await palette(page).getByRole("button", { name: "怯えて" }).click();
  await expect.poll(() => rawLineText(editor(page))).toBe("[fearful]こんにちは、今日はいい天気ですね");
  await palette(page).getByRole("searchbox").fill("zzzz");
  await expect(palette(page).getByText("見つかりません")).toBeVisible();
  expect((await tabs.boundingBox())!.y).toBe(y);
});

test("Enter on a keyboard-focused chip inserts at the last editor caret", async ({ page }) => {
  await startV5(page);
  await selectRange(page, 1, 1);
  await openPalette(page);
  await palette(page).getByRole("button", { name: "怒って" }).focus();
  await page.keyboard.press("Enter");
  await expect.poll(() => rawLineText(editor(page))).toBe("こ[angry]んにちは、今日はいい天気ですね");
});

test("dragging a chip into the editor inserts at the drop point", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  const chip = palette(page).getByRole("button", { name: "怒って" });
  const box = (await chip.boundingBox())!;
  const target = (await editor(page).boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 20, box.y - 20, { steps: 4 });
  await page.mouse.move(target.x + 4, target.y + target.height / 2, { steps: 8 });
  await page.mouse.up();
  await expect.poll(() => rawLineText(editor(page))).toBe("[angry]こんにちは、今日はいい天気ですね");
});

test("a window shorter than the panel scrolls inside the body and keeps the tab bar", async ({ page }) => {
  await startV5(page);
  await page.setViewportSize({ width: 1280, height: 340 });
  await openPalette(page);
  const body = palette(page).locator(".expression-tag-palette-body");
  expect(await body.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true);
  await expect(palette(page).getByRole("tablist")).toBeInViewport();
});

test("a v4.1 selection keeps the emoji palette", async ({ page }) => {
  await installMockApi(page, { registeredTts: true });
  await page.goto("/");
  await page.getByRole("navigation", { name: "アプリケーションメニュー" }).getByRole("button", { name: "表情パレット", exact: true }).hover();
  await expect(page.getByLabel("表情パレットメニュー")).toHaveAttribute("data-expression-control", "emoji");
  await expect(page.locator(".emoji-palette button")).toHaveCount(45);
  await expect(page.getByTestId("expression-tag-palette")).toHaveCount(0);
});

const menu = (page: Page) => page.getByLabel("表情パレットメニュー");
const panelHeights = { expression: 382, sound: 251, scope: 218 } as const;

test("the expression tab fits at the minimum window size without scrolling", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  const body = palette(page).locator(".expression-tag-palette-body");
  expect(await body.evaluate((element) => element.scrollHeight <= element.clientHeight)).toBe(true);
  expect(await palette(page).evaluate((element) => element.scrollHeight <= element.clientHeight)).toBe(true);
});

test("each tab's outer panel height follows the panel size tokens", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  const heights: Record<string, number> = {};
  for (const [name, tab] of [
    ["表情", "expression"],
    ["音", "sound"],
    ["範囲", "scope"],
  ] as const) {
    await palette(page).getByRole("tab", { name }).click();
    heights[tab] = Math.round((await menu(page).boundingBox())!.height);
  }
  expect(heights).toEqual(panelHeights);
});

for (const [name, tab] of [
  ["表情", "expression"],
  ["音", "sound"],
  ["範囲", "scope"],
] as const) {
  test(`the ${tab} tab matches its visual baseline`, async ({ page }) => {
    await startV5(page);
    await openPalette(page);
    await palette(page).getByRole("tab", { name }).click();
    await expect(menu(page)).toHaveScreenshot(`expression-palette-${tab}.png`, { animations: "disabled" });
  });
}

test("the empty search result matches its visual baseline", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  await palette(page).getByRole("searchbox").fill("zzzz");
  await expect(palette(page).getByText("見つかりません")).toBeVisible();
  await expect(menu(page)).toHaveScreenshot("expression-palette-empty-search.png", { animations: "disabled", caret: "hide" });
});

test("keyboard focus on a chip or tab shows the shared focus ring, not the hover style", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  await page.keyboard.press("Shift");
  for (const target of [palette(page).getByRole("button", { name: "怒って" }), palette(page).getByRole("tab", { name: "音" })]) {
    await target.focus();
    await expect(target).toBeFocused();
    const style = await target.evaluate((element) => {
      const computed = getComputedStyle(element);
      return { outlineStyle: computed.outlineStyle, outlineWidth: computed.outlineWidth, boxShadow: computed.boxShadow };
    });
    expect(style).toMatchObject({ outlineStyle: "solid", outlineWidth: "3px", boxShadow: "none" });
  }
});

test("hovering or focusing chips and tabs never moves or resizes them", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  const chip = palette(page).getByRole("button", { name: "怒って" });
  const tab = palette(page).getByRole("tab", { name: "音" });
  const variantItem = palette(page).getByRole("button", { name: "楽しく" });
  const variantBefore = await variantItem.boundingBox();
  await variantItem.hover();
  expect(await variantItem.boundingBox()).toEqual(variantBefore);
  await variantItem.focus();
  expect(await variantItem.boundingBox()).toEqual(variantBefore);
  const chipBefore = await chip.boundingBox();
  const tabBefore = await tab.boundingBox();
  await chip.hover();
  expect(await chip.boundingBox()).toEqual(chipBefore);
  await tab.hover();
  expect(await tab.boundingBox()).toEqual(tabBefore);
  await chip.focus();
  expect(await chip.boundingBox()).toEqual(chipBefore);
  await tab.focus();
  expect(await tab.boundingBox()).toEqual(tabBefore);
  expect(await chip.boundingBox()).toEqual(chipBefore);
});

const variantBubble = (page: Page) => page.getByRole("group", { name: "楽しくの細かい種類" });

test("the variant bubble opens on hover without moving anything, stays inside the viewport and off its item", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  const chips = palette(page).locator(".expression-chip");
  const before = await chips.evaluateAll((nodes) => nodes.map((node) => JSON.stringify(node.getBoundingClientRect())));
  const item = palette(page).getByRole("button", { name: "楽しく" });
  await item.hover();
  await expect(variantBubble(page)).toBeVisible();
  expect(await chips.evaluateAll((nodes) => nodes.map((node) => JSON.stringify(node.getBoundingClientRect())))).toEqual(before);
  const bubble = (await variantBubble(page).boundingBox())!;
  const anchor = (await item.boundingBox())!;
  expect(bubble.x).toBeGreaterThanOrEqual(8);
  expect(bubble.y).toBeGreaterThanOrEqual(8);
  expect(bubble.x + bubble.width).toBeLessThanOrEqual(1280 - 8);
  expect(bubble.y + bubble.height).toBeLessThanOrEqual(900 - 8);
  expect(bubble.y + bubble.height <= anchor.y || bubble.y >= anchor.y + anchor.height).toBe(true);
  const variant = variantBubble(page).getByRole("button", { name: "元気に" });
  const box = (await variant.boundingBox())!;
  expect(await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest(".expression-chip")?.textContent, [box.x + box.width / 2, box.y + box.height / 2])).toBe("元気に");
  await page.keyboard.press("Escape");
  await expect(variantBubble(page)).toHaveCount(0);
});

test("the pointer can travel from the item to its bubble and click a variant", async ({ page }) => {
  await startV5(page);
  await selectRange(page, 0, 0);
  await openPalette(page);
  await palette(page).getByRole("button", { name: "楽しく" }).hover();
  await expect(variantBubble(page)).toBeVisible();
  await variantBubble(page).getByRole("button", { name: "陽気に" }).click();
  await expect.poll(() => rawLineText(editor(page))).toBe("[upbeat]こんにちは、今日はいい天気ですね");
  await expect(variantBubble(page)).toHaveCount(0);
});

test("a variant is chosen by keyboard and inserted at the remembered caret", async ({ page }) => {
  await startV5(page);
  await selectRange(page, 1, 1);
  await openPalette(page);
  await palette(page).getByRole("button", { name: "楽しく" }).focus();
  await expect(variantBubble(page)).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await expect(variantBubble(page).getByRole("button", { name: "元気に" })).toBeFocused();
  await expect(palette(page)).toBeVisible();
  await page.keyboard.press("Enter");
  await expect.poll(() => rawLineText(editor(page))).toBe("こ[cheerful, animated]んにちは、今日はいい天気ですね");
});

test("dragging a variant chip from the bubble into the editor inserts its tag", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  await palette(page).getByRole("button", { name: "棒読み" }).hover();
  const chip = page.getByRole("group", { name: "棒読みの細かい種類" }).getByRole("button", { name: "平坦" });
  await expect(chip).toBeVisible();
  const box = (await chip.boundingBox())!;
  const target = (await editor(page).boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 20, box.y - 20, { steps: 4 });
  await page.mouse.move(target.x + 4, target.y + target.height / 2, { steps: 8 });
  await page.mouse.up();
  await expect.poll(() => rawLineText(editor(page))).toBe("[flat monotone]こんにちは、今日はいい天気ですね");
});

test("the variant bubble stays inside a short window while the palette body scrolls", async ({ page }) => {
  await startV5(page);
  await page.setViewportSize({ width: 1280, height: 340 });
  await openPalette(page);
  await palette(page).getByRole("button", { name: "楽しく" }).hover();
  await expect(variantBubble(page)).toBeVisible();
  await palette(page)
    .locator(".expression-tag-palette-body")
    .evaluate((body) => body.scrollBy(0, 40));
  const bubble = (await variantBubble(page).boundingBox())!;
  expect(bubble.y).toBeGreaterThanOrEqual(0);
  expect(bubble.y + bubble.height).toBeLessThanOrEqual(340);
});

test("the variant bubble matches its visual baseline", async ({ page }) => {
  await startV5(page);
  await openPalette(page);
  await palette(page).getByRole("button", { name: "楽しく" }).hover();
  await expect(variantBubble(page)).toBeVisible();
  await expect(page).toHaveScreenshot("expression-variant-bubble.png", { animations: "disabled", caret: "hide", clip: { x: 0, y: 380, width: 1280, height: 520 } });
});
