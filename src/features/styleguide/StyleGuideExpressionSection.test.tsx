import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { readStyle } from "../shared/readStyle.fixture";
import { ExpressionPrimitivesSection } from "./StyleGuideExpressionSection";

const tokensCss = readStyle("tokens.css");

describe("ExpressionPrimitivesSection", () => {
  it("catalogs the tag palette sample and every panel token it lists", () => {
    const { container } = render(<ExpressionPrimitivesSection />);
    expect(screen.getByTestId("expression-tag-palette")).toBeInTheDocument();
    const bubble = screen.getByRole("group", { name: "楽しくの細かい種類" });
    expect(bubble.textContent).toContain("元気に");
    const listed = [...container.querySelectorAll("code")].map((code) => code.textContent ?? "");
    expect(listed.length).toBeGreaterThan(0);
    for (const token of listed) expect(tokensCss).toContain(`${token}:`);
    for (const token of ["family-label-width", "scope-label-voice", "scope-label-speed", "scope-label-strength", "variant-bubble-max-width"]) expect(listed).toContain(`--scena-expression-${token}`);
  });
});
