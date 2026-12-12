// @vitest-environment jsdom
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { RecommendedLlm } from "../../api-llm";
import { BuiltInLlmDialog } from "./BuiltInLlmDialog";
import { RecommendedLlmBox } from "./RecommendedLlmBox";
import { approximateSize } from "./recommendedLlm";

vi.mock("../shared/platform", () => ({ isWindows: () => true }));
afterEach(() => vi.restoreAllMocks());

const large = { tier: "26b-a4b", repoId: "JMingo/gemma-4-26B-A4B-it-Japanese-96e-GGUF", revision: "r", variant: "gemma-4-26B-A4B-it-Japanese-96e-Q4_K_M", displayName: "Gemma 4 26B-A4B Japanese-96e", downloadBytes: 13129643936, installed: false } as const;
const mid = { tier: "26b-a4b-72e", repoId: "JMingo/gemma-4-26B-A4B-it-qat-japanese-pruned-GGUF", revision: "r", variant: "gemma-4-26B-A4B-it-qat-japanese-72e-Q4_0", displayName: "Gemma 4 26B-A4B Japanese 72e", downloadBytes: 8609829824, installed: false } as const;
const top = { tier: "31b", repoId: "unsloth/gemma-4-31b-it-UD-MLX-4bit", revision: "r", variant: null, displayName: "Gemma 4 31B", downloadBytes: 23304754954, installed: false } as const;
const small = { tier: "e4b", repoId: "unsloth/gemma-4-E4B-it-GGUF", revision: "r", variant: "gemma-4-E4B-it-UD-Q4_K_XL", displayName: "Gemma 4 E4B", downloadBytes: 5126306944, installed: false } as const;
const ready = (value: RecommendedLlm) => ({ status: "ready" as const, value });
const box = () => screen.getByRole("region", { name: "この PC へのおすすめ" });

it("formats pinned sizes as whole decimal gigabytes", () => {
  expect(approximateSize(13129643936)).toBe("約13GB");
  expect(approximateSize(23304754954)).toBe("約23GB");
  expect(approximateSize(5126306944)).toBe("約5GB");
});

it("A: recommends 26B-A4B with a download button", () => {
  const download = vi.fn();
  render(<RecommendedLlmBox state={ready({ tier: "26b-a4b", model: large })} busy={false} onDownload={download} onOpenExternal={vi.fn()} />);
  expect(box()).toHaveTextContent("この PC へのおすすめ");
  expect(box()).toHaveTextContent("Gemma 4 26B-A4B Japanese-96e（約13GB）");
  expect(box()).toHaveTextContent("台本づくりに十分な品質で動く見込みです。");
  expect(box()).not.toHaveClass("is-warning");
  expect(within(box()).queryByRole("button", { name: "外部LLMを設定する" })).not.toBeInTheDocument();
  fireEvent.click(within(box()).getByRole("button", { name: "ダウンロード" }));
  expect(download).toHaveBeenCalledWith(large);
});

it("A (middle tier): shows the 72e model with state A wording", () => {
  const download = vi.fn();
  render(<RecommendedLlmBox state={ready({ tier: "26b-a4b-72e", model: mid })} busy={false} onDownload={download} onOpenExternal={vi.fn()} />);
  expect(box()).toHaveTextContent("この PC へのおすすめ");
  expect(box()).toHaveTextContent("Gemma 4 26B-A4B Japanese 72e（約9GB）");
  expect(box()).toHaveTextContent("台本づくりに十分な品質で動く見込みです。");
  expect(box()).not.toHaveClass("is-warning");
  fireEvent.click(within(box()).getByRole("button", { name: "ダウンロード" }));
  expect(download).toHaveBeenCalledWith(mid);
});

it("A0: recommends 31B with the slower-but-best wording", () => {
  const download = vi.fn();
  render(<RecommendedLlmBox state={ready({ tier: "31b", model: top })} busy={false} onDownload={download} onOpenExternal={vi.fn()} />);
  expect(box()).toHaveTextContent("この PC へのおすすめ");
  expect(box()).toHaveTextContent("Gemma 4 31B（約23GB）");
  expect(box()).toHaveTextContent("いちばん品質の高い台本を書けます。そのぶん生成には時間がかかります。");
  expect(box()).not.toHaveTextContent("台本づくりに十分な品質で動く見込みです。");
  expect(box()).not.toHaveClass("is-warning");
  fireEvent.click(within(box()).getByRole("button", { name: "ダウンロード" }));
  expect(download).toHaveBeenCalledWith(top);
});

it("B: warns about the small model and puts the external LLM first", () => {
  const download = vi.fn();
  const external = vi.fn();
  render(<RecommendedLlmBox state={ready({ tier: "e4b", model: small })} busy={false} onDownload={download} onOpenExternal={external} />);
  expect(box()).toHaveClass("is-warning");
  expect(box()).toHaveTextContent("⚠ この PC で動くのは小さいモデルだけです");
  expect(box()).toHaveTextContent("Gemma 4 E4B（約5GB）は動きますが、台本の内容の品質はかなり落ちます。品質を重視する場合は、外部のLLM（Anthropic など）との連携をおすすめします。");
  const [first, second] = within(box()).getAllByRole("button");
  expect(first).toHaveTextContent("外部LLMを設定する");
  expect(first).toHaveClass("primary");
  expect(second).toHaveTextContent("E4Bをダウンロード");
  expect(second).toHaveClass("secondary");
  fireEvent.click(first);
  fireEvent.click(second);
  expect(external).toHaveBeenCalledOnce();
  expect(download).toHaveBeenCalledWith(small);
});

it("C: only guides to external LLM settings when no model fits", () => {
  render(<RecommendedLlmBox state={ready({ tier: null, model: null })} busy={false} onDownload={vi.fn()} onOpenExternal={vi.fn()} />);
  expect(box()).toHaveTextContent("品質を重視する場合は、外部のLLM（Anthropic など）との連携をおすすめします。");
  expect(
    within(box())
      .getAllByRole("button")
      .map((button) => button.textContent),
  ).toEqual(["外部LLMを設定する"]);
});

it.each([
  ["31b", top, "ダウンロード"],
  ["26b-a4b", large, "ダウンロード"],
  ["e4b", small, "E4Bをダウンロード"],
] as const)("shows an installed %s model without a download button", (tier, model, label) => {
  render(<RecommendedLlmBox state={ready({ tier, model: { ...model, installed: true } })} busy={false} onDownload={vi.fn()} onOpenExternal={vi.fn()} />);
  expect(within(box()).getByRole("status")).toHaveTextContent("追加済み");
  expect(within(box()).queryByRole("button", { name: label })).not.toBeInTheDocument();
});

it("shows loading and error states without blocking the dialog", () => {
  const { rerender } = render(<RecommendedLlmBox state={{ status: "loading" }} busy={false} onDownload={vi.fn()} />);
  expect(within(box()).getByRole("status")).toHaveTextContent("この PC を確認しています…");
  expect(within(box()).queryByRole("button")).not.toBeInTheDocument();
  rerender(<RecommendedLlmBox state={{ status: "error" }} busy={false} onDownload={vi.fn()} />);
  expect(within(box()).getByRole("alert")).toHaveTextContent("おすすめを確認できませんでした。");
});

it("disables actions while another addition is running", () => {
  render(<RecommendedLlmBox state={ready({ tier: "e4b", model: small })} busy onDownload={vi.fn()} onOpenExternal={vi.fn()} />);
  for (const button of within(box()).getAllByRole("button")) expect(button).toBeDisabled();
});

it("downloads the pinned variant through the managed download and opens external settings from the dialog", async () => {
  vi.spyOn(api, "recommendedLlmModel").mockResolvedValue({ tier: "26b-a4b", model: large });
  const start = vi.spyOn(api, "downloadHuggingFace").mockResolvedValue({ id: "job", state: "queued" });
  vi.spyOn(api, "huggingFaceDownload").mockResolvedValue({ id: "job", repoId: large.repoId, state: "downloading", downloadedBytes: 0, totalBytes: large.downloadBytes, currentFile: null, error: null, errorCategory: null } as never);
  const cancel = vi.spyOn(api, "cancelHuggingFaceDownload").mockResolvedValue({ id: "job", state: "cancelling" } as never);
  render(<BuiltInLlmDialog onAdded={vi.fn()} onClose={vi.fn()} onOpenExternal={vi.fn()} />);
  await act(async () => {});
  await act(async () => {
    fireEvent.click(within(box()).getByRole("button", { name: "ダウンロード" }));
  });
  expect(start).toHaveBeenCalledWith(large.repoId, large.variant);
  expect(screen.getByRole("region", { name: "モデル取得状況" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Hugging Faceから探す/ })).toBeDisabled();
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "追加を取り消す" }));
  });
  expect(cancel).toHaveBeenCalledWith("job");
});

it("opens the external LLM settings from guidance C", async () => {
  vi.spyOn(api, "recommendedLlmModel").mockResolvedValue({ tier: null, model: null });
  const external = vi.fn();
  render(<BuiltInLlmDialog onAdded={vi.fn()} onClose={vi.fn()} onOpenExternal={external} />);
  await act(async () => {});
  fireEvent.click(within(box()).getByRole("button", { name: "外部LLMを設定する" }));
  expect(external).toHaveBeenCalledOnce();
});
