import { expect, test } from "@playwright/test";
import { installMockApi } from "./mock-api";

const job = {
  id: "assistant-tags-e2e",
  operation: "paraphrase",
  status: "completed",
  phase: "completed",
  message: "提案を確認できます。",
  overallProgress: 100,
  proposalId: "proposal-tags-e2e",
  sourceSignature: "signature-tags-e2e",
  freeTagCount: 1,
  groups: [
    {
      id: "group-tags-e2e",
      sceneId: "scene-1",
      sceneTitle: "駅前",
      atomic: false,
      contiguous: true,
      warnings: [],
      originalRows: [{ id: "line-1", characterId: "cast-sara", characterName: "佐倉 紗良", text: "雨、やっと上がったね。", stageDirection: "", enabled: true, hasTakes: false }],
      rows: [
        {
          id: "row-tags-e2e",
          originalLineId: "line-1",
          characterId: "cast-sara",
          characterName: "佐倉 紗良",
          text: "[soft exhale]ようやく雨が止んだね。[soft chuckle]",
          stageDirection: "",
          speechRate: 1.05,
          gapSeconds: 0.8,
          freeTags: [{ tag: "soft chuckle", reason: "小さく笑う" }],
        },
      ],
    },
  ],
};

const withText = (text: string) => ({ ...job, groups: [{ ...job.groups[0], rows: [{ ...job.groups[0].rows[0], text }] }] });

test("the preview of a tags job shows chips and a dashed free chip that hover does not move", async ({ page }) => {
  await installMockApi(page, { v5Tts: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await page.route("**/api/lines/assistant/jobs", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(job) }));
  const card = page.locator('[data-line-id="line-1"]');
  await card.hover();
  await card.getByRole("button", { name: "書き直す" }).click();
  const dialog = page.getByRole("dialog", { name: "AIで台本を編集" });
  await dialog.getByRole("button", { name: /提案を生成/ }).click();

  const proposed = dialog.locator(".is-proposed .script-assistant-dialogue");
  await expect(proposed.locator(".line-chip")).toHaveCount(2);
  await expect(dialog.getByText("自由タグ 1件")).toBeVisible();
  const free = proposed.locator(".line-chip.is-free");
  await expect(free).toHaveCount(1);
  await expect(free).toHaveCSS("border-top-style", "dashed");
  await expect(proposed.locator('.line-chip[data-raw="[soft exhale]"]')).toHaveCSS("border-top-style", "solid");

  const targets = [free, proposed.locator('.line-chip[data-raw="[soft exhale]"]'), proposed, dialog.locator(".script-assistant-preview-group")];
  const boxes = () => Promise.all(targets.map((target) => target.boundingBox()));
  const before = await boxes();
  await free.hover();
  await expect(page.getByRole("tooltip")).toHaveText("自由タグ　小さく笑う");
  expect(await boxes()).toEqual(before);
});

test("a free chip at the end of a joined pair keeps the seam", async ({ page }) => {
  await installMockApi(page, { v5Tts: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  const joined = withText("[soft exhale][soft chuckle]ようやく雨が止んだね。");
  await page.route("**/api/lines/assistant/jobs", (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(joined) }));
  const card = page.locator('[data-line-id="line-1"]');
  await card.hover();
  await card.getByRole("button", { name: "書き直す" }).click();
  const dialog = page.getByRole("dialog", { name: "AIで台本を編集" });
  await dialog.getByRole("button", { name: /提案を生成/ }).click();
  const free = dialog.locator(".is-proposed .line-chip.is-free");
  await expect(free).toHaveAttribute("data-chain", "end");
  await expect(free).toHaveCSS("border-left-color", "rgba(0, 0, 0, 0)");
  await expect(free).toHaveCSS("border-top-style", "dashed");
});
