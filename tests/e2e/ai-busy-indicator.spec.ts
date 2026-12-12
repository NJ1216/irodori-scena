import { expect, test, type Locator, type Page } from "@playwright/test";
import { installMockApi } from "./mock-api";

async function openGuide(page: Page) {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/style-guide");
  await expect(page.getByRole("heading", { name: "SCENA スタイルガイド" })).toBeVisible();
  await page.locator("#ai-activity").scrollIntoViewIfNeeded();
}

// Freeze the page clock so elapsed-time assertions do not depend on machine speed.
async function freezeClock(page: Page) {
  await page.clock.pauseAt(new Date((await page.evaluate(() => Date.now())) + 100));
}

async function shot(target: Locator, name: string) {
  await target.screenshot({ path: test.info().outputPath(`${name}.png`) });
}

// The button must not move or resize between states (AGENTS.md: hover and state feedback never reflow).
async function expectSameBox(target: Locator, before: { x: number; y: number; width: number; height: number } | null) {
  expect(await target.boundingBox()).toEqual(before);
}

test("the style guide AI running states keep their look", async ({ page }) => {
  await page.clock.install({ time: new Date("2026-12-12T03:00:00Z") });
  await openGuide(page);
  await freezeClock(page);
  const states = page.getByTestId("styleguide-ai-activity");
  await shot(states, "states");
  await expect(states).toHaveScreenshot("styleguide-ai-activity.png", { animations: "disabled", caret: "hide" });
});

test("a cancellable AI action keeps one size through running, elapsed, cancel and landing", async ({ page }) => {
  await page.clock.install({ time: new Date("2026-12-12T03:00:00Z") });
  await openGuide(page);
  await freezeClock(page);
  const demo = page.getByTestId("styleguide-ai-activity-demo");
  const button = demo.locator(".scena-ai-action").first();
  const other = demo.locator(".scena-ai-action").nth(1);
  const field = demo.getByRole("textbox", { name: "AIの結果を受け取る欄" });
  const original = await field.inputValue();
  const idle = await button.boundingBox();
  const fieldBox = await field.boundingBox();
  await shot(demo, "idle");

  await button.click();
  await page.mouse.move(0, 0);
  await expect(button).toHaveAccessibleName("アイディアを広げる: 考え中");
  await expect(button).toHaveAttribute("aria-busy", "true");
  await expect(field).toHaveAttribute("readonly", "");
  await expect(demo.locator(".scena-ai-receiving")).toHaveClass(/is-ai-busy/);
  await expect(other).toBeDisabled();
  await expectSameBox(button, idle);
  expect(await field.boundingBox()).toEqual(fieldBox);
  await shot(demo, "running");

  await page.clock.fastForward(6_000);
  await expect(button.locator(".scena-ai-layer-run")).toHaveText("考え中… 6秒");
  await expect(button).toHaveAccessibleName("アイディアを広げる: 考え中 6秒。押すと中止します");
  await expectSameBox(button, idle);
  await shot(demo, "running-elapsed");

  await button.hover();
  await expect(button.locator(".scena-ai-layer-cancel")).toBeVisible();
  await expect(button.locator(".scena-ai-layer-run")).toBeHidden();
  await expectSameBox(button, idle);
  await shot(demo, "hover-cancel");

  await button.click();
  await expect(button).toHaveAccessibleName("✦ アイディアを広げる");
  await expect(field).not.toHaveAttribute("readonly", "");
  await expect(field).toHaveValue(original);
  await expect(demo.locator(".scena-ai-receiving")).not.toHaveClass(/is-ai-landed/);
  await expectSameBox(button, idle);

  await button.click();
  await page.mouse.move(0, 0);
  await page.clock.fastForward(14_000);
  await expect(field).not.toHaveValue(original);
  await expect(demo.locator(".scena-ai-receiving")).toHaveClass(/is-ai-landed/);
  await expectSameBox(button, idle);
  await shot(demo, "landed");
  await page.clock.fastForward(1_700);
  await expect(demo.locator(".scena-ai-receiving")).not.toHaveClass(/is-ai-landed/);
});

test("a fast double-click starts the run and does not cancel it", async ({ page }) => {
  await openGuide(page);
  const demo = page.getByTestId("styleguide-ai-activity-demo");
  const button = demo.locator(".scena-ai-action").first();
  const field = demo.getByRole("textbox", { name: "AIの結果を受け取る欄" });
  await button.dblclick();
  await page.mouse.move(0, 0);
  await expect(button).toHaveAttribute("aria-busy", "true");
  await expect(field).toHaveAttribute("readonly", "");
  // Still running once cancel is armed, so the second press was not taken as a cancel.
  await expect(button).toHaveAccessibleName("アイディアを広げる: 考え中。押すと中止します");
  await expect(button).toHaveAttribute("aria-busy", "true");
});

test("keyboard focus keeps the running label and elapsed time, and Enter still cancels", async ({ page, browserName }) => {
  await page.clock.install({ time: new Date("2026-12-12T03:00:00Z") });
  await openGuide(page);
  await freezeClock(page);
  const demo = page.getByTestId("styleguide-ai-activity-demo");
  const button = demo.locator(".scena-ai-action").first();
  const field = demo.getByRole("textbox", { name: "AIの結果を受け取る欄" });
  const original = await field.inputValue();
  const idle = await button.boundingBox();
  await button.click();
  await page.mouse.move(0, 0);
  await page.clock.fastForward(12_000);
  // Reach the button by keyboard so it is :focus-visible in every engine; macOS WebKit moves to buttons with Option+Tab.
  const back = browserName === "webkit" ? "Alt+Shift+Tab" : "Shift+Tab";
  await field.focus();
  for (let step = 0; step < 12 && !(await button.evaluate((node) => node === document.activeElement)); step += 1) await page.keyboard.press(back);
  await expect(button).toBeFocused();
  expect(await button.evaluate((node) => node.matches(":focus-visible"))).toBe(true);
  await expect(button).toHaveAccessibleName("アイディアを広げる: 考え中 12秒。押すと中止します");
  await expect(button.locator(".scena-ai-layer-run")).toBeVisible();
  await expect(button.locator(".scena-ai-layer-run")).toHaveText("考え中… 12秒");
  await expect(button.locator(".scena-ai-layer-cancel")).toBeHidden();
  await expect(button).toHaveCSS("background-color", "rgb(239, 250, 247)");
  await expectSameBox(button, idle);
  await shot(demo, "running-focus");
  await page.keyboard.press("Enter");
  await expect(button).not.toHaveAttribute("aria-busy", "true");
  await expect(field).toHaveValue(original);
});

test("an AI action without cancel shows the elapsed time only", async ({ page }) => {
  await page.clock.install({ time: new Date("2026-12-12T03:00:00Z") });
  await openGuide(page);
  await freezeClock(page);
  const demo = page.getByTestId("styleguide-ai-activity-demo");
  const guess = demo.getByRole("button", { name: "読みを推測" });
  const idle = await guess.boundingBox();
  await guess.click();
  const running = demo.locator(".scena-ai-action.is-running");
  await expect(running).toHaveAccessibleName("読みを推測: 考え中");
  await expect(running).toHaveAttribute("aria-disabled", "true");
  await page.clock.fastForward(5_500);
  await running.hover();
  await expect(running.locator(".scena-ai-layer-cancel")).toHaveCount(0);
  await expect(running.locator(".scena-ai-layer-run")).toHaveText("考え中… 5秒");
  await expect(running).toHaveCSS("cursor", "progress");
  await expectSameBox(running, idle);
  await shot(demo, "not-cancellable");
  await running.click({ force: true });
  await expect(running).toHaveAttribute("aria-busy", "true");
});

test("reduced motion keeps the running colours without any motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openGuide(page);
  const states = page.getByTestId("styleguide-ai-activity");
  const running = states.locator(".scena-ai-action.is-running").first();
  await expect(running.locator(".scena-ai-dots > i")).toHaveCSS("animation-name", "none");
  await expect(running.locator(".scena-ai-flow")).toHaveCSS("stroke-dasharray", "none");
  await expect(running.locator(".scena-ai-flow rect")).toHaveCSS("animation-name", "none");
  await expect(states.locator(".scena-ai-receiving.is-ai-busy .scena-ai-flow")).toHaveCSS("stroke-dasharray", "none");
  await expect(running).toHaveCSS("background-color", "rgb(239, 250, 247)");
  await shot(states, "reduced-motion");
});

test("cancelling the AI draft theme request stops it on the server and leaves the theme unchanged", async ({ page }) => {
  await installMockApi(page);
  const cancelKeys: string[] = [];
  const requestKeys: string[] = [];
  let answer = null as ((theme: string) => void) | null;
  await page.route("**/api/llm/inline/*/cancel", async (route) => {
    cancelKeys.push(new URL(route.request().url()).pathname.split("/")[4]);
    await route.fulfill({ json: { ok: true } });
  });
  await page.route("**/api/drafts/theme-suggestion", async (route) => {
    requestKeys.push(route.request().headers()["x-scena-cancel-key"] ?? "");
    const theme = await new Promise<string>((resolve) => (answer = resolve));
    await route.fulfill({ json: { theme } }).catch(() => undefined);
  });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await page.getByRole("button", { name: "AI台本" }).click();
  await page.getByRole("button", { name: /佐倉/ }).first().click();
  const field = page.getByRole("textbox", { name: "テーマ／状況" });
  await field.fill("放課後の教室で、ふたりが約束を思い出す。");
  const expand = page.getByRole("button", { name: "✦ アイディアを広げる" });
  await page.locator(".draft-theme-field").scrollIntoViewIfNeeded();
  const idle = await expand.boundingBox();

  await expand.click();
  // Cancel is armed half a second after the start; the name says so once it is.
  const running = page.getByRole("button", { name: "アイディアを広げる: 考え中。押すと中止します" });
  await expect(running).toBeVisible();
  await expect(field).toHaveAttribute("readonly", "");
  await expect(page.getByRole("button", { name: "✦ おまかせ台本" })).toBeDisabled();
  await expectSameBox(running, idle);
  await expect.poll(() => requestKeys.length).toBe(1);
  await shot(page.locator(".draft-theme-field"), "draft-running");

  await running.click();
  await expect.poll(() => cancelKeys).toEqual(requestKeys);
  await expect(field).not.toHaveAttribute("readonly", "");
  await expect(field).toHaveValue("放課後の教室で、ふたりが約束を思い出す。");
  answer?.("届いてはいけない案");
  await expect(field).toHaveValue("放課後の教室で、ふたりが約束を思い出す。");

  await expand.click();
  await expect.poll(() => requestKeys.length).toBe(2);
  answer?.("広げたテーマ");
  await expect(field).toHaveValue("広げたテーマ");
  await expect(page.locator(".draft-theme-field .scena-ai-receiving")).toHaveClass(/is-ai-landed/);
  expect(cancelKeys).toHaveLength(1);
  await shot(page.locator(".draft-theme-field"), "draft-landed");
});

const dictionaryEntry = (id: string, term: string, reading: string) => ({
  id,
  term,
  reading,
  source: "manual",
  characterId: null,
  sourceKeys: ["manual"],
  suggestedReading: "",
  userEdited: false,
  locked: false,
  scopes: ["project"],
  globalId: null,
  projectId: id,
});

test("読みを推測 shows the elapsed time, keeps blank readings uneditable and highlights the filled ones", async ({ page }) => {
  await installMockApi(page);
  let answer = null as (() => void) | null;
  await page.route("**/api/pronunciation-dictionary?*", (route) => route.fulfill({ json: [dictionaryEntry("m1", "約束", ""), dictionaryEntry("m2", "放課後", "ほうかご")] }));
  await page.route("**/api/pronunciation-dictionary/change", async (route) => {
    await new Promise<void>((resolve) => (answer = resolve));
    await route.fulfill({ json: { entries: [dictionaryEntry("m1", "約束", "やくそく"), dictionaryEntry("m2", "放課後", "ほうかご")], affectedLineIds: [] } });
  });
  await page.clock.install({ time: new Date("2026-12-12T03:00:00Z") });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await page.getByRole("button", { name: "辞書", exact: true }).click();
  await freezeClock(page);
  const section = page.locator(".manual-dictionary-section");
  const guess = section.getByRole("button", { name: "読みを推測" });
  const idle = await guess.boundingBox();
  await guess.click();
  const running = section.locator(".scena-ai-action.is-running");
  await page.clock.fastForward(6_000);
  await expect(running.locator(".scena-ai-layer-run")).toHaveText("考え中… 6秒");
  await expectSameBox(running, idle);
  const blank = section.getByRole("button", { name: "約束 の読みを編集" });
  await expect(blank).toHaveAttribute("aria-disabled", "true");
  await blank.click({ force: true });
  await expect(section.getByRole("textbox", { name: "約束 の読み" })).toHaveCount(0);
  await expect(section.getByRole("button", { name: "放課後 の読みを編集" })).not.toHaveAttribute("aria-disabled", "true");
  await page.mouse.move(0, 0);
  await shot(section, "dictionary-running");
  answer?.();
  await expect(section.getByRole("button", { name: "約束 の読みを編集" })).toHaveText("やくそく");
  await expect(section.getByRole("button", { name: "約束 の読みを編集" }).locator("..")).toHaveClass(/is-ai-landed/);
  await shot(section, "dictionary-landed");
});
