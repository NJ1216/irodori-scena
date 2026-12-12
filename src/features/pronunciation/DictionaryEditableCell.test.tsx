import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DictionaryEditableCell } from "./DictionaryEditableCell";

function cell(props: { value?: string; receiving: boolean; locked?: boolean; onSave?: (value: string) => Promise<void> }) {
  return <DictionaryEditableCell value={props.value ?? ""} label="読み" locked={props.locked} receiving={props.receiving} onSave={props.onSave ?? vi.fn(() => Promise.resolve())} onLockChange={vi.fn(() => Promise.resolve())} />;
}

describe("DictionaryEditableCell during 読みを推測", () => {
  it("makes an editor that was already open read-only and keeps it from saving", () => {
    const onSave = vi.fn(() => Promise.resolve());
    const view = render(cell({ receiving: false, onSave }));
    fireEvent.click(screen.getByRole("button", { name: "読みを編集" }));
    fireEvent.change(screen.getByRole("textbox", { name: "読み" }), { target: { value: "よみ" } });
    view.rerender(cell({ receiving: true, onSave }));
    const input = screen.getByRole("textbox", { name: "読み" });
    expect(input).toHaveAttribute("readonly");
    expect(input).toHaveValue("よみ");
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.blur(input);
    expect(onSave).not.toHaveBeenCalled();
  });

  it("lets an untouched open editor take the reading that landed, so leaving it keeps that reading", () => {
    const onSave = vi.fn(() => Promise.resolve());
    const view = render(cell({ receiving: false, onSave }));
    fireEvent.click(screen.getByRole("button", { name: "読みを編集" }));
    view.rerender(cell({ receiving: true, onSave }));
    view.rerender(cell({ value: "すいそく", receiving: false, onSave }));
    const input = screen.getByRole("textbox", { name: "読み" });
    expect(input).toHaveValue("すいそく");
    fireEvent.blur(input);
    expect(onSave).not.toHaveBeenCalled();
  });

  it("disables the pin of a blank, unpinned row during the run only", () => {
    const view = render(cell({ receiving: true }));
    expect(screen.getByRole("button", { name: "読みを固定" })).toBeDisabled();
    view.rerender(cell({ receiving: false }));
    expect(screen.getByRole("button", { name: "読みを固定" })).toBeEnabled();
    view.rerender(cell({ receiving: true, locked: true }));
    expect(screen.getByRole("button", { name: "読みを固定解除" })).toBeEnabled();
  });

  it("closes an untouched editor that was left during the run once the reading lands", async () => {
    const onSave = vi.fn(() => Promise.resolve());
    const view = render(cell({ receiving: false, onSave }));
    fireEvent.click(screen.getByRole("button", { name: "読みを編集" }));
    view.rerender(cell({ receiving: true, onSave }));
    fireEvent.blur(screen.getByRole("textbox", { name: "読み" }));
    view.rerender(cell({ value: "すいそく", receiving: false, onSave }));
    expect(await screen.findByRole("button", { name: "読みを編集" })).toHaveTextContent("すいそく");
    expect(screen.queryByRole("textbox", { name: "読み" })).toBeNull();
    expect(onSave).not.toHaveBeenCalled();
  });

  it("saves what the user typed and left during the run once it ends, then closes", async () => {
    const onSave = vi.fn(() => Promise.resolve());
    const view = render(cell({ receiving: false, onSave }));
    fireEvent.click(screen.getByRole("button", { name: "読みを編集" }));
    fireEvent.change(screen.getByRole("textbox", { name: "読み" }), { target: { value: "よみ" } });
    view.rerender(cell({ receiving: true, onSave }));
    fireEvent.blur(screen.getByRole("textbox", { name: "読み" }));
    expect(onSave).not.toHaveBeenCalled();
    view.rerender(cell({ receiving: false, onSave }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith("よみ"));
    await waitFor(() => expect(screen.queryByRole("textbox", { name: "読み" })).toBeNull());
  });

  it("stays a normal editor when it kept focus through the run", () => {
    const onSave = vi.fn(() => Promise.resolve());
    const view = render(cell({ receiving: false, onSave }));
    fireEvent.click(screen.getByRole("button", { name: "読みを編集" }));
    view.rerender(cell({ receiving: true, onSave }));
    view.rerender(cell({ receiving: false, onSave }));
    const input = screen.getByRole("textbox", { name: "読み" });
    expect(input).not.toHaveAttribute("readonly");
    expect(input).toHaveFocus();
    fireEvent.change(input, { target: { value: "よみ" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSave).toHaveBeenCalledWith("よみ");
  });
});
