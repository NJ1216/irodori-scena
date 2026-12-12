import { expect, test } from "@playwright/test";
import { placeRawSelection, rawLineText, editor, startWithText } from "./line-raw-text";

test("a delivery tag is gold italic text smaller than the body, and hovering it moves nothing", async ({ page }) => {
  await startWithText(page, "[calm]こんにちは");
  const gold = editor(page).locator(".line-delivery-text");
  await expect(gold).toHaveCount(1);
  await expect(editor(page).locator(".line-chip")).toHaveCount(0);
  await expect(gold).toHaveText("（落ち着いて）");
  const look = await gold.evaluate((element) => {
    const probe = document.createElement("span");
    probe.style.color = "var(--scena-delivery-text-color)";
    document.body.append(probe);
    const token = getComputedStyle(probe).color;
    probe.remove();
    const style = getComputedStyle(element);
    return { color: style.color, token, italic: style.fontStyle, synthesis: style.fontSynthesisStyle, size: parseFloat(style.fontSize), body: parseFloat(getComputedStyle(element.parentElement!).fontSize) };
  });
  expect(look.color).toBe(look.token);
  expect(look.italic).toBe("italic");
  expect(look.synthesis).toBe("auto");
  expect(look.size).toBeLessThan(look.body);
  // Hovering the row first lets the empty line-head label finish its documented "base-delivery expand" (which shifts the body by design),
  // so what is measured is only the effect of hovering the gold tag itself.
  await page.locator(".line-card").first().locator(".line-meta").hover();
  await page
    .locator(".line-card")
    .first()
    .locator(".base-delivery-label")
    .evaluate((element) => Promise.all(element.getAnimations().map((animation) => animation.finished)));
  const before = await editor(page).boundingBox();
  const box = await gold.boundingBox();
  await gold.hover();
  await expect(page.getByRole("tooltip")).toHaveText("落ち着いて  calm");
  // WebKit re-rasterizes the hovered text at a sub-pixel offset (0.03 px measured); a real hover reflow moves a whole pixel or more.
  expectSameBox(await gold.boundingBox(), box);
  expectSameBox(await editor(page).boundingBox(), before);
});

function expectSameBox(actual: { x: number; y: number; width: number; height: number } | null, expected: typeof actual) {
  expect(actual && expected).toBeTruthy();
  for (const key of ["x", "y", "width", "height"] as const) expect(Math.abs(actual![key] - expected![key])).toBeLessThan(0.1);
}

test("Backspace after a delivery tag removes the whole tag and one undo restores it", async ({ page }) => {
  await startWithText(page, "あ[calm, measured narration]い");
  await placeRawSelection(editor(page), 27);
  await page.keyboard.press("Backspace");
  await expect.poll(() => rawLineText(editor(page))).toBe("あい");
  await page.keyboard.press("ControlOrMeta+Z");
  await expect.poll(() => rawLineText(editor(page))).toBe("あ[calm, measured narration]い");
  await expect(editor(page).locator(".line-delivery-text")).toHaveText("（ニュース原稿風）");
});
