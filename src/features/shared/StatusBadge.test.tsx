import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  it("renders its text as plain inline text with the tone class", () => {
    render(<StatusBadge tone="new">NEW</StatusBadge>);
    const badge = screen.getByText("NEW");
    expect(badge).toHaveClass("status-badge", "is-new");
    expect(badge).not.toHaveAttribute("aria-hidden");
    expect(badge.tagName).toBe("SPAN");
  });
});
