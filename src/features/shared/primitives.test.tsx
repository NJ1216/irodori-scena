// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Chip } from "./Chip";
import { readStyle } from "./readStyle.fixture";
import { SearchField } from "./SearchField";
import { SegmentedTabs } from "./SegmentedTabs";

const primitivesCss = readStyle("expression-primitives.css");
const tokensCss = readStyle("tokens.css");

const TABS = [
  { id: "a", label: "A" },
  { id: "b", label: "B" },
  { id: "c", label: "C" },
] as const;

describe("SegmentedTabs", () => {
  it("marks the active tab, switches on click, and uses equal-width segments", () => {
    const onChange = vi.fn();
    render(<SegmentedTabs tabs={[...TABS]} value="b" onChange={onChange} ariaLabel="group" />);
    expect(screen.getByRole("tablist", { name: "group" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "B" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("aria-selected", "false");
    fireEvent.click(screen.getByRole("tab", { name: "C" }));
    expect(onChange).toHaveBeenCalledWith("c");
    expect(primitivesCss).toMatch(/\.segmented-tab\s*\{[^}]*flex:\s*1 1 0/);
  });

  it("moves with arrow keys, wrapping at both ends, and Home/End", () => {
    const onChange = vi.fn();
    render(<SegmentedTabs tabs={[...TABS]} value="c" onChange={onChange} ariaLabel="group" />);
    const active = screen.getByRole("tab", { name: "C" });
    expect(active).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("tabindex", "-1");
    fireEvent.keyDown(active, { key: "ArrowRight" });
    expect(onChange).toHaveBeenLastCalledWith("a");
    fireEvent.keyDown(active, { key: "ArrowLeft" });
    expect(onChange).toHaveBeenLastCalledWith("b");
    fireEvent.keyDown(active, { key: "Home" });
    expect(onChange).toHaveBeenLastCalledWith("a");
    fireEvent.keyDown(active, { key: "End" });
    expect(onChange).toHaveBeenLastCalledWith("c");
  });
});

describe("Chip", () => {
  it("fires onClick once and forwards drag handlers", () => {
    const onClick = vi.fn();
    const onDragStart = vi.fn();
    render(<Chip label="落ち着いて" colorKey="calm" title="[calm]" onClick={onClick} draggable onDragStart={onDragStart} />);
    const chip = screen.getByRole("button", { name: "落ち着いて" });
    expect(chip).toHaveAttribute("title", "[calm]");
    expect(chip).toHaveAttribute("data-color-key", "calm");
    fireEvent.click(chip);
    expect(onClick).toHaveBeenCalledTimes(1);
    fireEvent.dragStart(chip);
    expect(onDragStart).toHaveBeenCalledTimes(1);
  });

  it("keeps the label accessible when icon-only and marks the round variant", () => {
    render(<Chip label="息を吸う" colorKey="calm" icon={<svg data-testid="i" />} iconOnly onClick={() => {}} />);
    const chip = screen.getByRole("button", { name: "息を吸う" });
    expect(chip).toHaveClass("is-icon-only");
    expect(screen.getByTestId("i")).toBeInTheDocument();
  });

  it("changes hover and focus feedback by colour only, never by movement or size", () => {
    const rules = [...primitivesCss.matchAll(/\.expression-chip[^{]*:(?:hover|focus-visible)[^{]*\{([^}]*)\}/g)];
    expect(rules.length).toBeGreaterThan(0);
    for (const [, body] of rules) {
      expect(body).not.toMatch(/transform|translate|margin|padding|width|height|top:|left:|border-width/);
    }
  });

  it("has colour tokens for every colour key the catalog uses", async () => {
    const { EXPRESSION_ENTRIES } = await import("../expression/expressionCatalog");
    for (const key of new Set(EXPRESSION_ENTRIES.map((entry) => entry.colorKey))) {
      for (const part of ["bg", "fg", "border"]) expect(tokensCss).toContain(`--scena-expression-${key}-${part}:`);
    }
  });
});

describe("SearchField", () => {
  it("reports typed text immediately", () => {
    const onChange = vi.fn();
    render(<SearchField value="" onChange={onChange} ariaLabel="search" placeholder="p" />);
    const input = screen.getByRole("searchbox", { name: "search" });
    expect(input).toHaveAttribute("placeholder", "p");
    fireEvent.change(input, { target: { value: "笑" } });
    expect(onChange).toHaveBeenCalledWith("笑");
  });

  it("does not report partial text during IME composition, only after compositionend", () => {
    const onChange = vi.fn();
    render(<SearchField value="" onChange={onChange} ariaLabel="search" />);
    const input = screen.getByRole("searchbox", { name: "search" }) as HTMLInputElement;
    fireEvent.compositionStart(input);
    fireEvent.change(input, { target: { value: "わ" } });
    fireEvent.change(input, { target: { value: "わら" } });
    expect(onChange).not.toHaveBeenCalled();
    expect(input.value).toBe("わら");
    fireEvent.compositionEnd(input, { target: { value: "笑" } });
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith("笑");
  });
});
