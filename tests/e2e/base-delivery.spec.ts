import { expect, test, type Page } from "@playwright/test";
import { rawLineText } from "./line-raw-text";
import { installMockApi } from "./mock-api";

const lineCard = (page: Page, index: number) => page.locator(".line-card").nth(index);
const labelOf = (page: Page, index: number) => lineCard(page, index).locator(".base-delivery-label");
const picker = (page: Page) => page.getByRole("dialog", { name: "基本の話し方" });

async function start(page: Page, options: Parameters<typeof installMockApi>[1] = {}) {
  await installMockApi(page, { v5Tts: true, lineCount: 4, ...options });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await expect(page.locator(".line-card").first()).toBeVisible();
}

/** The empty label has no width until the row is hovered, so a user hovers the row first. */
async function openPicker(page: Page, index: number) {
  await lineCard(page, index).locator(".line-meta").hover();
  await expect.poll(() => labelWidth(page, index)).toBeGreaterThan(0);
  // Click only once the expand transition is over, so the target is not still moving.
  await labelOf(page, index).evaluate((element) => Promise.all(element.getAnimations().map((animation) => animation.finished)));
  await labelOf(page, index).click();
}
/** The first Escape may only close a variant bubble, so press again until the picker is gone. */
async function closePicker(page: Page) {
  for (let attempt = 0; attempt < 3 && (await picker(page).count()) > 0; attempt++) {
    await page.keyboard.press("Escape");
    await page.waitForTimeout(100);
  }
  await expect(picker(page)).toHaveCount(0);
}
const labelWidth = (page: Page, index: number) => labelOf(page, index).evaluate((element) => element.getBoundingClientRect().width);
const editorOf = (page: Page, index: number) => lineCard(page, index).locator(".line-text-editor");

test("the empty label has zero width until the row is hovered, then expands and shifts the body", async ({ page }) => {
  await start(page);
  const label = labelOf(page, 1);
  await page.mouse.move(2, 2);
  expect(await labelWidth(page, 1)).toBe(0);
  const bodyX = await editorOf(page, 1).evaluate((element) => {
    const range = document.createRange();
    range.setStart(element.firstChild!, 0);
    range.setEnd(element.firstChild!, 1);
    return range.getBoundingClientRect().left;
  });
  await lineCard(page, 1).locator(".line-meta").hover();
  await expect.poll(() => labelWidth(page, 1)).toBeGreaterThan(40);
  await expect(label).toHaveText("（指定なし）");
  // The label grows through a transition; measure the shifted body only once it has finished.
  await label.evaluate((element) => Promise.all(element.getAnimations().map((animation) => animation.finished)));
  const shifted = await editorOf(page, 1).evaluate((element) => {
    const range = document.createRange();
    range.setStart(element.firstChild!, 0);
    range.setEnd(element.firstChild!, 1);
    return range.getBoundingClientRect().left;
  });
  expect(shifted).toBeGreaterThan(bodyX + 40);
  const labelRight = (await label.boundingBox())!;
  const gapAfter = shifted - (labelRight.x + labelRight.width);
  expect(gapAfter).toBeGreaterThan(1);
  expect(gapAfter).toBeLessThan(6);
  await page.mouse.move(2, 2);
  await expect.poll(() => labelWidth(page, 1)).toBe(0);
});

test("the empty label stays expanded while typing in the row", async ({ page }) => {
  await start(page);
  await page.mouse.move(2, 2);
  await editorOf(page, 1).click();
  await page.keyboard.type("あ");
  await page.mouse.move(2, 2);
  await expect.poll(() => labelWidth(page, 1)).toBeGreaterThan(40);
});

test("the label is inline before the text: same line, left of the body, outside the editable element", async ({ page }) => {
  await start(page);
  const label = labelOf(page, 0);
  await openPicker(page, 0);
  await page.keyboard.press("Escape");
  const info = await lineCard(page, 0).evaluate((card) => {
    const labelElement = card.querySelector(".base-delivery-label")!;
    const editor = card.querySelector(".line-text-editor")!;
    const range = document.createRange();
    range.setStart(editor.firstChild!, 0);
    range.setEnd(editor.firstChild!, 1);
    const first = range.getBoundingClientRect();
    const box = labelElement.getBoundingClientRect();
    return { inside: editor.contains(labelElement), labelRight: box.right, labelTop: box.top, labelBottom: box.bottom, textLeft: first.left, textTop: first.top, textBottom: first.bottom };
  });
  expect(info.inside).toBe(false);
  expect(info.textLeft - info.labelRight).toBeGreaterThan(1);
  expect(info.textLeft - info.labelRight).toBeLessThan(6);
  expect(info.textTop).toBeGreaterThanOrEqual(info.labelTop - 1);
  expect(info.textBottom).toBeLessThanOrEqual(info.labelBottom + 1);
  await expect(label).toHaveCSS("font-style", "normal");
  await expect(label.locator(".base-delivery-label-text")).toHaveCSS("font-style", "italic");
});

test("typing and Backspace at the line start act on raw offset 0 and never remove the label", async ({ page }) => {
  await start(page);
  await openPicker(page, 0);
  await picker(page).getByRole("button", { name: "ニュース原稿風" }).click();
  await closePicker(page);
  const editor = editorOf(page, 0);
  const before = await editor.innerText();
  await editor.focus();
  await editor.evaluate((element) => {
    const range = document.createRange();
    range.setStart(element.firstChild!, 0);
    range.collapse(true);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
  });
  await page.keyboard.press("Backspace");
  await expect(labelOf(page, 0)).toHaveText("（ニュース原稿風）");
  expect(await editor.innerText()).toBe(before);
  await page.keyboard.type("ア");
  await expect(editor).toHaveText("ア" + before);
  await expect(labelOf(page, 0)).toHaveText("（ニュース原稿風）");
  await page.keyboard.press("Control+a");
  await page.keyboard.press("Control+c");
  await page.keyboard.press("Delete");
  await expect(labelOf(page, 0)).toHaveText("（ニュース原稿風）");
});

test("clicking the expanded empty label opens the picker", async ({ page }) => {
  await start(page);
  await openPicker(page, 1);
  await expect(picker(page)).toBeVisible();
});

test("the picker stays inside the viewport for the first and last line, off the label, and receives clicks", async ({ page }) => {
  await start(page);
  for (const index of [0, 3]) {
    const label = labelOf(page, index);
    await label.scrollIntoViewIfNeeded();
    await openPicker(page, index);
    const box = await picker(page).boundingBox();
    const anchor = (await label.boundingBox())!;
    expect(box!.y).toBeGreaterThanOrEqual(0);
    expect(box!.y + box!.height).toBeLessThanOrEqual(900);
    expect(box!.x + box!.width).toBeLessThanOrEqual(1280);
    expect(box!.y + box!.height <= anchor.y || box!.y >= anchor.y + anchor.height).toBe(true);
    const hit = await page.evaluate(({ x, y }) => document.elementFromPoint(x, y)?.closest('[role="dialog"]')?.getAttribute("aria-labelledby") !== null, { x: box!.x + 20, y: box!.y + 20 });
    expect(hit).toBe(true);
    await page.keyboard.press("Escape");
    await expect(picker(page)).toHaveCount(0);
  }
});

test("each choice is one line patch, the label follows it and the body is never touched", async ({ page }) => {
  await start(page);
  const patches: unknown[] = [];
  await page.route("**/api/lines/*", async (route) => {
    if (route.request().method() === "PATCH") patches.push(route.request().postDataJSON().changes);
    await route.fallback();
  });
  const body = lineCard(page, 0).locator(".line-text-editor");
  const bodyText = await body.innerText();
  await openPicker(page, 0);
  await picker(page).getByRole("button", { name: "ニュース原稿風" }).click();
  await picker(page).getByRole("button", { name: "棒読み" }).click();
  await expect(labelOf(page, 0)).toHaveText("（ニュース原稿風）（棒読み）");
  expect(await body.innerText()).toBe(bodyText);
  await picker(page).getByRole("button", { name: "指定なし" }).click();
  await expect(labelOf(page, 0)).toHaveText("（指定なし）");
  expect(patches).toEqual([{ baseDelivery: ["calm, measured narration"] }, { baseDelivery: ["calm, measured narration", "deadpan"] }, { baseDelivery: [] }]);
});

test("keyboard path: Tab to the label, Enter, arrows, Space, Esc", async ({ page }) => {
  await start(page);
  await labelOf(page, 0).focus();
  await page.keyboard.press("Enter");
  await expect(picker(page)).toBeVisible();
  await expect(picker(page).getByRole("button", { name: "指定なし" })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await picker(page).getByRole("button", { name: "楽しく" }).focus();
  await expect(page.locator("[data-variant-bubble]")).toHaveCount(1);
  // The first Esc closes only the variant bubble; the picker stays.
  await page.keyboard.press("Escape");
  await expect(page.locator("[data-variant-bubble]")).toHaveCount(0);
  await expect(picker(page)).toBeVisible();
  await page.keyboard.press("Space");
  await expect(labelOf(page, 0)).not.toHaveText("（指定なし）");
  await page.keyboard.press("Escape");
  await expect(picker(page)).toHaveCount(0);
  await expect(labelOf(page, 0)).toBeFocused();
});

test("v4.1 lines have no label and keep their layout", async ({ page }) => {
  await start(page, { v5Tts: false });
  await expect(page.locator(".base-delivery-label")).toHaveCount(0);
  const columns = await lineCard(page, 0)
    .locator(".line-main")
    .evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(" ").length);
  expect(columns).toBe(4);
});

/** First glyph of the body and the label text, both as client rects. */
async function firstLineRects(page: Page, index: number) {
  return lineCard(page, index).evaluate((card) => {
    const editor = card.querySelector(".line-text-editor")!;
    const first = document.createTreeWalker(editor, NodeFilter.SHOW_TEXT, { acceptNode: (node) => (node.textContent?.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP) }).nextNode()!;
    const range = document.createRange();
    range.setStart(first, 0);
    range.setEnd(first, 1);
    const glyph = range.getBoundingClientRect();
    const text = card.querySelector(".base-delivery-label-text")!.getBoundingClientRect();
    const label = card.querySelector(".base-delivery-label")!.getBoundingClientRect();
    return { glyphMid: glyph.top + glyph.height / 2, glyphBottom: glyph.bottom, textMid: text.top + text.height / 2, textBottom: text.bottom, labelTop: label.top, labelHeight: label.height };
  });
}

test("the label text sits on the first line of a normal line (vertical centre and bottom within 2px)", async ({ page }) => {
  await start(page);
  await openPicker(page, 0);
  await picker(page).getByRole("button", { name: "ニュース原稿風" }).click();
  await closePicker(page);
  const rects = await firstLineRects(page, 0);
  console.log("baseline offsets (px): centre", rects.textMid - rects.glyphMid, "bottom", rects.textBottom - rects.glyphBottom);
  expect(Math.abs(rects.textMid - rects.glyphMid)).toBeLessThan(2);
  expect(Math.abs(rects.textBottom - rects.glyphBottom)).toBeLessThan(2.5);
});

test("a chip on the first line moves neither the text nor the label, and is centred on the glyphs", async ({ page }) => {
  await start(page);
  await openPicker(page, 0);
  await picker(page).getByRole("button", { name: "ニュース原稿風" }).click();
  await closePicker(page);
  const editor = editorOf(page, 0);
  await editor.click();
  await page.keyboard.press("End");
  const before = await firstLineRects(page, 0);
  await page.keyboard.type("[pause]");
  await expect(editor.locator(".line-chip")).toHaveCount(1);
  const after = await firstLineRects(page, 0);
  // The card itself may scroll when the line saves, so compare the first-line text against the label, not the page.
  expect(Math.abs(after.glyphBottom - after.labelTop - (before.glyphBottom - before.labelTop))).toBeLessThan(0.5);
  expect(Math.abs(after.textMid - after.glyphMid)).toBeLessThan(2);
  // Chip and first glyph in one read, so a scroll between two reads cannot skew the comparison.
  const offset = await editor.evaluate((element) => {
    const chip = element.querySelector(".line-chip")!.getBoundingClientRect();
    const first = document.createTreeWalker(element, NodeFilter.SHOW_TEXT, { acceptNode: (node) => (node.textContent?.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP) }).nextNode()!;
    const range = document.createRange();
    range.setStart(first, 0);
    range.setEnd(first, 1);
    const glyph = range.getBoundingClientRect();
    return chip.top + chip.height / 2 - (glyph.top + glyph.height / 2);
  });
  expect(Math.abs(offset)).toBeLessThan(1.5);
});

test("a long multi-selection is never cut off: it keeps its natural width and wraps only beyond the editor width", async ({ page }) => {
  await start(page);
  await page.route("**/api/lines/*", (route) => route.fallback());
  await openPicker(page, 0);
  for (const name of ["ニュース原稿風", "棒読み", "楽しく", "嬉しそうに"]) {
    const button = picker(page).getByRole("button", { name });
    if (await button.count()) await button.first().click();
  }
  await closePicker(page);
  const label = labelOf(page, 0);
  const sizes = await label.evaluate((element) => ({ client: element.clientWidth, scroll: element.scrollWidth, clientH: element.clientHeight, scrollH: element.scrollHeight, text: element.textContent }));
  expect(sizes.scroll).toBeLessThanOrEqual(sizes.client + 1);
  expect(sizes.scrollH).toBeLessThanOrEqual(sizes.clientH + 1);
  await expect(label).not.toHaveCSS("text-overflow", "ellipsis");
  await page.setViewportSize({ width: 700, height: 900 });
  const narrow = await label.evaluate((element) => ({ scroll: element.scrollWidth, client: element.clientWidth, scrollH: element.scrollHeight, clientH: element.clientHeight }));
  expect(narrow.scroll).toBeLessThanOrEqual(narrow.client + 1);
  expect(narrow.scrollH).toBeLessThanOrEqual(narrow.clientH + 1);
});

test("clicking just left of the first character places the caret instead of opening the picker", async ({ page }) => {
  await start(page);
  await openPicker(page, 0);
  await picker(page).getByRole("button", { name: "ニュース原稿風" }).click();
  await closePicker(page);
  const gap = await lineCard(page, 0).evaluate((card) => {
    const editor = card.querySelector(".line-text-editor")!;
    const range = document.createRange();
    range.setStart(editor.firstChild!, 0);
    range.setEnd(editor.firstChild!, 1);
    const glyph = range.getBoundingClientRect();
    const label = card.querySelector(".base-delivery-label")!.getBoundingClientRect();
    return { x: (label.right + glyph.left) / 2, y: glyph.top + glyph.height / 2, width: glyph.left - label.right };
  });
  expect(gap.width).toBeGreaterThan(2);
  await page.mouse.click(gap.x, gap.y);
  await expect(picker(page)).toHaveCount(0);
  await expect(editorOf(page, 0)).toBeFocused();
});

test("dropping a palette item on the label inserts at raw offset 0 of that line", async ({ page }) => {
  await start(page);
  await openPicker(page, 0);
  await picker(page).getByRole("button", { name: "ニュース原稿風" }).click();
  await closePicker(page);
  await page.getByRole("navigation", { name: "アプリケーションメニュー" }).getByRole("button", { name: "表情パレット", exact: true }).hover();
  const palette = page.getByTestId("expression-tag-palette");
  await expect(palette).toBeVisible();
  const chip = palette.getByRole("button", { name: "怒って" });
  const box = (await chip.boundingBox())!;
  const target = (await labelOf(page, 0).boundingBox())!;
  const before = await rawLineText(editorOf(page, 0));
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 20, box.y - 20, { steps: 4 });
  await page.mouse.move(target.x + target.width / 2, target.y + target.height / 2, { steps: 8 });
  await page.mouse.up();
  await expect.poll(() => rawLineText(editorOf(page, 0))).toBe("[angry]" + before);
  await expect(labelOf(page, 0)).toHaveText("（ニュース原稿風）");
});

const ownerLine = "俺は橋口聖道。[soft breathy chuckle]ご存知の通り[brief pause]、石川県に生息している[pause][throat clear]<slow><emphasis>シティゴリラだッ！</emphasis></slow>";
const ownerRuby = [
  { id: "p-1", start: 2, end: 4, text: "橋口", reading: "はしぐち" },
  { id: "p-2", start: 4, end: 6, text: "聖道", reading: "まさみち" },
];
const firstLineCases: [string, NonNullable<Parameters<typeof installMockApi>[1]>["firstLine"]][] = [
  ["the owner's wrapped line with ruby, chips and scopes", { text: ownerLine, baseDelivery: ["nervous"], pronunciations: ownerRuby }],
  ["ruby on the first line", { text: "俺は橋口聖道。", baseDelivery: ["nervous"], pronunciations: ownerRuby }],
  ["a chip on the first line", { text: "雨[pause]、やっと上がったね。", baseDelivery: ["nervous"] }],
  ["a scope band on the first line", { text: "雨<slow>やっと上がった</slow>ね。", baseDelivery: ["nervous"] }],
  ["the expanded empty label beside a scope band", { text: "雨<slow>やっと上がった</slow>ね。" }],
];
for (const [name, firstLine] of firstLineCases) {
  test(`the label text sits on the first line's baseline: ${name}`, async ({ page }) => {
    await start(page, { firstLine });
    await lineCard(page, 0).locator(".line-meta").hover();
    await expect.poll(() => labelWidth(page, 0)).toBeGreaterThan(0);
    await labelOf(page, 0).evaluate((element) => Promise.all(element.getAnimations().map((animation) => animation.finished)));
    // Label text and the first body glyph (not a ruby reading, chip or zero-width scope marker) in one read, so a scroll cannot skew them.
    // The baselines are read from zero-size inline-block probes (their bottom edge is the baseline): box bottoms differ by font
    // (Yu Gothic on Windows gives 13.6px and 16px line boxes whose bottoms are 1px apart on one baseline).
    const rects = await lineCard(page, 0).evaluate((card) => {
      const editor = card.querySelector(".line-text-editor")!;
      const visible = (node: Node) => (node.textContent ?? "").replace(/[\s\u{200b}]/gu, "") !== "" && !node.parentElement?.closest("rt, .line-chip");
      const first = document.createTreeWalker(editor, NodeFilter.SHOW_TEXT, { acceptNode: (node) => (visible(node) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP) }).nextNode()!;
      const range = document.createRange();
      range.setStart(first, 0);
      range.setEnd(first, 1);
      const glyph = range.getBoundingClientRect();
      const labelText = card.querySelector(".base-delivery-label-text")!;
      const text = labelText.getBoundingClientRect();
      const probe = () => Object.assign(document.createElement("span"), { style: "display:inline-block;width:0;height:0;vertical-align:baseline" });
      const labelProbe = labelText.appendChild(probe());
      const glyphProbe = first.parentNode!.insertBefore(probe(), first);
      const baseline = labelProbe.getBoundingClientRect().bottom - glyphProbe.getBoundingClientRect().bottom;
      labelProbe.remove();
      glyphProbe.remove();
      return { baseline, middle: text.top + text.height / 2 - (glyph.top + glyph.height / 2) };
    });
    expect(Math.abs(rects.baseline)).toBeLessThan(0.5);
    expect(Math.abs(rects.middle)).toBeLessThan(2);
  });
}
