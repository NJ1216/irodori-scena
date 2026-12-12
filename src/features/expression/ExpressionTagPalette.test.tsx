// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { EXPRESSION_ENTRIES } from "./expressionCatalog";
import { ExpressionTagPalette } from "./ExpressionTagPalette";

const entry = (tag: string) => EXPRESSION_ENTRIES.find((item) => item.tag === tag)!;

function setup() {
  const onInsert = vi.fn();
  render(<ExpressionTagPalette onInsert={onInsert} onRefused={vi.fn()} />);
  return { onInsert, user: userEvent.setup() };
}

describe("ExpressionTagPalette", () => {
  it("starts on the expression tab with family rows and coloured delivery chips", () => {
    setup();
    expect(screen.getByRole("tab", { name: "表情" })).toHaveAttribute("aria-selected", "true");
    const chip = screen.getByRole("button", { name: "楽しく" });
    expect(chip).toHaveAttribute("data-color-key", "cheerful");
    expect(screen.getByText("怒り")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "ささやき" })).toBeNull();
  });

  it("switches between the three tabs and sizes the panel per tab", async () => {
    const { user } = setup();
    const palette = screen.getByTestId("expression-tag-palette");
    expect(palette).toHaveAttribute("data-tab", "expression");
    await user.click(screen.getByRole("tab", { name: "音" }));
    expect(palette).toHaveAttribute("data-tab", "sound");
    const sound = screen.getByRole("button", { name: "ため息" });
    expect(sound).not.toHaveClass("is-icon-only");
    expect(sound).toHaveTextContent("ため息");
    expect(sound.querySelector(".expression-chip-icon")).toBeNull();
    await user.click(screen.getByRole("tab", { name: "範囲" }));
    expect(palette).toHaveAttribute("data-tab", "scope");
    expect(screen.getByRole("button", { name: "ささやき" })).not.toHaveClass("is-icon-only");
    for (const group of ["声の出し方", "速さ", "強さ"]) expect(screen.getByText(group)).toBeInTheDocument();
  });

  it("inserts the entry on click, and on Enter and Space from the keyboard", async () => {
    const { onInsert, user } = setup();
    await user.click(screen.getByRole("button", { name: "楽しく" }));
    expect(onInsert).toHaveBeenLastCalledWith(entry("cheerful"));
    screen.getByRole("button", { name: "優しく" }).focus();
    await user.keyboard("{Enter}");
    expect(onInsert).toHaveBeenLastCalledWith(entry("gentle"));
    screen.getByRole("button", { name: "照れて" }).focus();
    await user.keyboard(" ");
    expect(onInsert).toHaveBeenLastCalledWith(entry("shy"));
    expect(onInsert).toHaveBeenCalledTimes(3);
  });

  it("narrows by label or tag across all tabs and groups matches by tab", async () => {
    const { user } = setup();
    await user.type(screen.getByRole("searchbox", { name: "表情パレット" }), "laugh");
    expect(screen.getByRole("button", { name: "声を上げて笑う" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "楽しく" })).toBeNull();
    const headings = screen.getAllByRole("heading").map((node) => node.textContent);
    expect(headings).toEqual(["音"]);
    await user.clear(screen.getByRole("searchbox", { name: "表情パレット" }));
    await user.type(screen.getByRole("searchbox", { name: "表情パレット" }), "soft");
    const results = screen.getByTestId("expression-tag-results");
    expect(
      within(results)
        .getAllByRole("heading")
        .map((node) => node.textContent),
    ).toEqual(["音", "範囲"]);
    expect(within(results).getByRole("button", { name: "静かに" })).toBeInTheDocument();
  });

  it("shows the empty result and keeps the tab bar", async () => {
    const { user } = setup();
    await user.type(screen.getByRole("searchbox", { name: "表情パレット" }), "zzzz");
    expect(screen.getByText("見つかりません")).toBeInTheDocument();
    expect(screen.getByRole("tablist")).toBeInTheDocument();
    expect(screen.getByRole("searchbox")).toHaveAttribute("placeholder", "表情・タグを検索");
  });
});
