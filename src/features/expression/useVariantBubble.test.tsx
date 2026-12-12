// @vitest-environment jsdom
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EXPRESSION_ENTRIES } from "./expressionCatalog";
import { ExpressionTagPalette } from "./ExpressionTagPalette";
import { VARIANT_CLOSE_GRACE_MS, VARIANT_OPEN_DELAY_MS } from "./useVariantBubble";

const VARIANTS = ["元気に", "陽気に", "生き生きと", "熱中して"];
const bubble = () => screen.queryByRole("group", { name: "楽しくの細かい種類" });
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

function setup() {
  const onInsert = vi.fn();
  render(<ExpressionTagPalette onInsert={onInsert} onRefused={vi.fn()} />);
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  return { onInsert, user, item: screen.getByRole("button", { name: "楽しく" }) };
}

describe("variant bubble", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    // Testing Library only advances fake timers for user-event when a jest global is present.
    vi.stubGlobal("jest", { advanceTimersByTime: vi.advanceTimersByTime });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("opens 300 ms after hovering an item and lists its variants, not the item itself", async () => {
    const { user, item } = setup();
    await user.hover(item);
    await wait(VARIANT_OPEN_DELAY_MS - 1);
    expect(bubble()).toBeNull();
    await wait(1);
    const group = bubble()!;
    expect(group).toBeInTheDocument();
    expect([...group.querySelectorAll("button")].map((chip) => chip.textContent)).toEqual(VARIANTS);
    expect(item).toHaveAttribute("aria-expanded", "true");
    expect(item).toHaveAttribute("aria-controls", group.id);
  });

  it("closes 200 ms after the pointer leaves, unless it reaches the bubble first", async () => {
    const { user, item } = setup();
    await user.hover(item);
    await wait(VARIANT_OPEN_DELAY_MS);
    await user.unhover(item);
    await wait(VARIANT_CLOSE_GRACE_MS - 1);
    expect(bubble()).toBeInTheDocument();
    await user.hover(screen.getByRole("button", { name: "元気に" }));
    await wait(VARIANT_CLOSE_GRACE_MS * 2);
    expect(bubble()).toBeInTheDocument();
    await user.unhover(screen.getByRole("button", { name: "元気に" }));
    await wait(VARIANT_CLOSE_GRACE_MS);
    expect(bubble()).toBeNull();
  });

  it("does not swap bubbles while the pointer crosses another item on its way", async () => {
    const { user, item } = setup();
    await user.hover(item);
    await wait(VARIANT_OPEN_DELAY_MS);
    await user.unhover(item);
    await user.hover(screen.getByRole("button", { name: "落ち着いて" }));
    await wait(VARIANT_CLOSE_GRACE_MS - 10);
    expect(bubble()).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "落ち着いての細かい種類" })).toBeNull();
  });

  it("opens at once on keyboard focus; ArrowDown enters, ArrowUp returns, Esc closes and refocuses the item", async () => {
    const { user, item } = setup();
    act(() => item.focus());
    expect(bubble()).toBeInTheDocument();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("button", { name: "元気に" })).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(item).toHaveFocus();
    expect(bubble()).toBeInTheDocument();
    await user.keyboard("{ArrowDown}{Escape}");
    expect(bubble()).toBeNull();
    expect(item).toHaveFocus();
  });

  it("inserts an item or a variant on click and closes", async () => {
    const { user, item, onInsert } = setup();
    await user.hover(item);
    await wait(VARIANT_OPEN_DELAY_MS);
    await user.click(item);
    expect(onInsert).toHaveBeenLastCalledWith(EXPRESSION_ENTRIES.find((entry) => entry.tag === "cheerful"));
    expect(bubble()).toBeNull();
    await user.unhover(item);
    await user.hover(item);
    await wait(VARIANT_OPEN_DELAY_MS);
    await user.click(screen.getByRole("button", { name: "元気に" }));
    expect(onInsert).toHaveBeenLastCalledWith(expect.objectContaining({ tag: "cheerful, animated", label: "元気に", parentTag: "cheerful" }));
    expect(bubble()).toBeNull();
  });

  it("keeps plain items bubble-free and clean: no popup attributes, no title, no marker glyph", () => {
    setup();
    const plain = screen.getByRole("button", { name: "優しく" });
    expect(plain).not.toHaveAttribute("aria-haspopup");
    const withVariants = screen.getByRole("button", { name: "楽しく" });
    expect(withVariants).toHaveAttribute("aria-haspopup", "true");
    for (const chip of [plain, withVariants]) {
      expect(chip).not.toHaveAttribute("title");
      expect(chip).not.toHaveAttribute("data-scena-tooltip");
    }
    expect(withVariants.textContent).toBe("楽しく");
  });

  it("lists a matching variant as a flat chip in search results, without a bubble", async () => {
    const { user, onInsert } = setup();
    await user.type(screen.getByRole("searchbox", { name: "表情パレット" }), "upbeat");
    const chip = screen.getByRole("button", { name: "陽気に" });
    expect(chip).not.toHaveAttribute("aria-haspopup");
    await user.hover(chip);
    await wait(VARIANT_OPEN_DELAY_MS);
    expect(screen.queryByRole("group")).toBeNull();
    await user.click(chip);
    expect(onInsert).toHaveBeenCalledWith(expect.objectContaining({ tag: "upbeat" }));
  });
});
