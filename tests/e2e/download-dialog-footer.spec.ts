import { expect, test } from "@playwright/test";
import { installMockApi } from "./mock-api";

async function openSettings(page: Parameters<typeof installMockApi>[0]) {
  await page.goto("/");
  await page.getByRole("button", { name: "設定", exact: true }).click();
}

async function expectProgressInDialogFooter(page: Parameters<typeof installMockApi>[0], progressSelector: string) {
  const dialog = page.getByRole("dialog");
  const progress = dialog.locator(progressSelector);
  await expect(progress).toBeVisible();
  await expect(progress.locator("xpath=ancestor::footer[1]")).toHaveClass(/dialog-footer/);
  await expect(dialog.locator("footer.dialog-footer")).toHaveCSS("position", "sticky");
  await expect(page.locator("footer.main-window-footer").locator(progressSelector)).toHaveCount(0);
}

test.beforeEach(async ({ page }) => {
  await installMockApi(page, { downloadsRunning: true, runtimeDownloadRunning: true });
  await openSettings(page);
});

test("keeps Irodori-TTS download progress in the dialog footer", async ({ page }) => {
  await page.locator(".model-selection-trigger").first().click();
  await page.getByRole("button", { name: /\+ 音声モデル/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator(".tts-catalog-card").filter({ hasText: "Irodori-TTS v4.1 Small" }).filter({ hasNotText: "Anime" }).getByRole("button", { name: "追加", exact: true }).click();
  await expectProgressInDialogFooter(page, ".tts-install-progress");
});

test("explains the long engine preparation without overflowing the dialog footer", async ({ page }) => {
  const GIB = 1024 ** 3;
  const environmentJob = {
    id: "tts-download-e2e",
    assetKind: "model",
    assetId: "Aratako/Irodori-TTS-v4.1-Small@2b28324",
    state: "running",
    stage: "environment",
    downloadedBytes: 30_000_000,
    totalBytes: 3_500_641_346,
    currentFile: "Python 3.10 / inference dependencies",
    error: null,
    stageStartedAt: Date.now() - 754_000,
    environmentDownload: { announcedCount: 14, doneCount: 5, announcedBytes: 4.3 * GIB, doneBytes: 1.1 * GIB },
  };
  await page.route(/\/api\/tts\/(downloads\/tts-download-e2e|models?\/.+\/downloads)$/, (route) => route.fulfill({ json: environmentJob }));
  await page.locator(".model-selection-trigger").first().click();
  await page.getByRole("button", { name: /\+ 音声モデル/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator(".tts-catalog-card").filter({ hasText: "Irodori-TTS v4.1 Small" }).filter({ hasNotText: "Anime" }).getByRole("button", { name: "追加", exact: true }).click();
  const progress = dialog.locator(".tts-install-progress");
  await expect(progress.getByText("音声エンジンの部品を準備中です。数GBのダウンロードがあり、回線によっては30分以上かかります。")).toBeVisible();
  await expect(progress.getByText(/^経過 12:3\d ・ 部品 5 \/ 14 個を取得済み（1\.1 \/ 4\.3 GB）$/)).toBeVisible();
  await expect(progress.getByText("Python 3.10 / inference dependencies")).toHaveCount(0);
  const footer = dialog.locator("footer.dialog-footer");
  expect(await footer.evaluate((element: HTMLElement) => element.scrollWidth <= element.clientWidth)).toBe(true);
  await expectProgressInDialogFooter(page, ".tts-install-progress");
  await dialog.screenshot({ path: test.info().outputPath("environment-progress.png") });
});

test("keeps LLM download progress in the dialog footer", async ({ page }) => {
  await page.locator(".model-selection-trigger").nth(1).click();
  await page.getByRole("button", { name: /\+ SCENA内蔵LLMにモデルを追加/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Hugging Faceから探す" }).click();
  await dialog.getByRole("button", { name: "検索", exact: true }).click();
  await dialog.getByText("E2E Model", { exact: true }).click();
  await dialog.getByRole("button", { name: "取得して追加" }).click();
  await expectProgressInDialogFooter(page, ".hf-download-status");
});

test("runtime management keeps its shared closing footer during installation", async ({ page }) => {
  await page.getByRole("button", { name: "oMLX管理" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("footer.dialog-footer")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "閉じる" })).toBeEnabled();
  await expect(dialog.getByRole("combobox")).toHaveCount(0);
});
