import { expect, test, type Locator, type Page } from "@playwright/test";

async function openGuide(page: Page) {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/style-guide");
  await expect(page.getByRole("heading", { name: "SCENA スタイルガイド" })).toBeVisible();
  await page.locator("#line-display").scrollIntoViewIfNeeded();
}

const sample = (page: Page, id: string) => page.getByTestId(id);

for (const id of ["styleguide-line-chips", "styleguide-line-bands", "styleguide-line-other"]) {
  test(`the style guide ${id} sample keeps its look`, async ({ page }) => {
    await openGuide(page);
    await expect(sample(page, id)).toHaveScreenshot(`${id}.png`, { animations: "disabled", caret: "hide" });
  });
}

test("the style guide scope name tag and its menu keep their look", async ({ page }) => {
  await openGuide(page);
  await expect(page.locator(".styleguide-static-overlay")).toHaveScreenshot("styleguide-scope-name.png", { animations: "disabled" });
});

test("the style guide line-head base delivery labels keep their look", async ({ page }) => {
  await openGuide(page);
  await expect(sample(page, "styleguide-base-delivery")).toHaveScreenshot("styleguide-base-delivery.png", { animations: "disabled" });
});

test("the style guide variant bubble keeps its look", async ({ page }) => {
  await openGuide(page);
  const bubble = page.getByTestId("styleguide-variant-bubble");
  await bubble.scrollIntoViewIfNeeded();
  await expect(bubble).toHaveScreenshot("styleguide-variant-bubble.png", { animations: "disabled" });
});

async function boxes(targets: Locator[]) {
  return Promise.all(targets.map((target) => target.boundingBox()));
}

// Hovering or focusing must not move or resize the control or what surrounds it.
async function expectStable(page: Page, subject: Locator, neighbours: Locator[], act: () => Promise<void>) {
  const before = await boxes([subject, ...neighbours]);
  await act();
  expect(await boxes([subject, ...neighbours])).toEqual(before);
  await page.mouse.move(0, 0);
}

test("hovering a chip changes no size or position", async ({ page }) => {
  await openGuide(page);
  const chips = sample(page, "styleguide-line-chips").locator(".line-chip");
  await expectStable(page, chips.first(), [chips.nth(1), chips.last(), sample(page, "styleguide-line-chips")], () => chips.first().hover());
});

test("hovering a band changes no size or position", async ({ page }) => {
  await openGuide(page);
  const bands = sample(page, "styleguide-line-bands").locator(".scope-band");
  await expectStable(page, bands.first(), [bands.nth(1), bands.last(), sample(page, "styleguide-line-bands")], () => bands.first().hover());
});

test("hovering or focusing the name tag changes no size or position", async ({ page }) => {
  await openGuide(page);
  const tag = page.getByTestId("styleguide-scope-name");
  const label = tag.locator(".scope-name-label");
  const close = tag.locator(".scope-name-close");
  const menu = page.locator(".styleguide-static-overlay .scope-name-menu");
  await expectStable(page, tag, [label, close, menu], () => label.hover());
  await expectStable(page, tag, [label, close, menu], () => close.hover());
  await expectStable(page, tag, [label, close, menu], () => close.focus());
  await expectStable(page, tag, [label, close, menu], () => label.focus());
});
