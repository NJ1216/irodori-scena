import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { readStyle } from "../shared/readStyle.fixture";
import { LineDisplaySection } from "./StyleGuideLineDisplaySection";

const tokensCss = readStyle("tokens.css");
const catalogued = (css: string, prefix: string) => [...css.matchAll(new RegExp(`(--scena-${prefix}[a-z0-9-]*):`, "g"))].map((match) => match[1]);

describe("LineDisplaySection", () => {
  it("draws every chip kind, the chain forms, the seven bands, the dimmed and invalid pieces and the name tag", () => {
    const { container } = render(<LineDisplaySection />);
    const sample = container;
    expect(sample.querySelector('.line-delivery-text[data-kind="delivery"]')).not.toBeNull();
    expect(sample.querySelector('.line-chip[data-kind="sound"]')).not.toBeNull();
    expect(sample.querySelector('.line-chip[data-kind="free"]')).not.toBeNull();
    expect(sample.querySelector('.line-chip[data-chain="start"]')).not.toBeNull();
    expect(sample.querySelector('.line-chip[data-chain="end"]')).not.toBeNull();
    expect([...sample.querySelectorAll(".scope-band")].map((band) => band.getAttribute("data-scope"))).toEqual(expect.arrayContaining(["whisper", "soft", "slow", "fast", "forceful", "emphasis", "stress"]));
    const heads = [...sample.querySelectorAll(".base-delivery-label")];
    expect(heads.some((head) => head.classList.contains("is-empty"))).toBe(true);
    expect(heads.some((head) => !head.classList.contains("is-empty") && (head.textContent ?? "").startsWith("（"))).toBe(true);
    expect(heads.map((head) => head.textContent)).toContain("（ニュース原稿風）");
    expect(sample.querySelector(".line-foreign")).not.toBeNull();
    expect(sample.querySelector("[data-invalid]")).not.toBeNull();
    expect(container.querySelector(".scope-name .scope-name-label")).not.toBeNull();
    expect(container.querySelector('.scope-name-menu [role="menuitemradio"][aria-checked="true"]')).not.toBeNull();
  });

  it("lists every line and scope token the stylesheets define, and only tokens that exist", () => {
    const { container } = render(<LineDisplaySection />);
    const listed = [...container.querySelectorAll("code")].map((code) => code.textContent ?? "");
    for (const token of listed) expect(tokensCss).toContain(`${token}:`);
    for (const token of [...catalogued(tokensCss, "line-"), ...catalogued(tokensCss, "scope-"), ...catalogued(tokensCss, "delivery-text-"), ...catalogued(tokensCss, "base-delivery-")]) expect(listed).toContain(token);
  });
});
