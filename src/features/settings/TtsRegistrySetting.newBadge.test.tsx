import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { TtsCatalogItem } from "../../types";
import { CatalogCard } from "./TtsRegistrySetting";

const card = (displayName: string, generation: string) => ({ id: displayName, displayName, generation, repo: "r", revision: "rev", installable: true, variants: [] }) as unknown as TtsCatalogItem;
const renderCard = (item: TtsCatalogItem) => render(<CatalogCard item={item} busy={false} onStart={vi.fn()} onVariant={vi.fn()} onChanged={vi.fn()} />);

describe("add-model card NEW tag", () => {
  it("shows NEW right after the title of the v5 card only", () => {
    const { unmount } = renderCard(card("Irodori-TTS v5 Small", "v5"));
    const title = screen.getByText("Irodori-TTS v5 Small");
    expect(title.nextElementSibling).toHaveTextContent("NEW");
    expect(title.nextElementSibling).toHaveClass("status-badge");
    unmount();
    renderCard(card("Irodori-TTS v4.1 Small", "v4.1"));
    expect(screen.queryByText("NEW")).not.toBeInTheDocument();
  });
});
