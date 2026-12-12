import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { BaseDeliveryLabel } from "./BaseDeliveryLabel";

function Harness({ initial = [], onChange = vi.fn(), disabled = false }: { initial?: string[]; onChange?: (next: string[]) => void; disabled?: boolean }) {
  const [values, setValues] = useState<string[]>(initial);
  return (
    <div>
      <BaseDeliveryLabel
        values={values}
        disabled={disabled}
        onChange={(next) => {
          onChange(next);
          setValues(next);
        }}
      />
      <p data-testid="body">本文</p>
    </div>
  );
}

const label = () => screen.getByRole("button", { name: /^基本の話し方：/ });
const open = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(label());
  return screen.getByRole("dialog", { name: "基本の話し方" });
};

describe("BaseDeliveryLabel", () => {
  it("reads the stored values as labels joined by the middle dot, unknown parts as written", () => {
    const { unmount } = render(<Harness initial={["calm", "calm, measured narration"]} />);
    expect(label()).toHaveTextContent("（落ち着いて）（ニュース原稿風）");
    expect(label()).toHaveAccessibleName("基本の話し方：落ち着いて　ニュース原稿風");
    expect(label()).toHaveAttribute("data-scena-tooltip", "基本の話し方　calm, calm, measured narration");
    unmount();
    render(<Harness initial={["calm, foo"]} />);
    expect(label()).toHaveTextContent("（落ち着いて）（foo）");
  });

  it("always lays out （指定なし） when empty, marked empty so CSS keeps it transparent", () => {
    render(<Harness />);
    expect(label()).toHaveTextContent("（指定なし）");
    expect(label()).toHaveClass("is-empty");
    expect(label()).toHaveAccessibleName("基本の話し方：指定なし");
    expect(label()).not.toHaveAttribute("data-scena-tooltip");
  });

  it("opens on click and closes on Esc, returning focus to the label", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(label()).toHaveAttribute("aria-haspopup", "dialog");
    await open(user);
    expect(label()).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(label()).toHaveFocus();
  });

  it("closes on a click outside", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await open(user);
    await user.click(screen.getByTestId("body"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("BaseDeliveryPicker choices", () => {
  it("toggles an item, then a variant from its bubble, then clears with 指定なし, one change each", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const picker = await open(user);
    const none = within(picker).getByRole("button", { name: "指定なし" });
    expect(none).toHaveAttribute("aria-pressed", "true");
    await user.click(within(picker).getByRole("button", { name: "楽しく" }));
    expect(onChange).toHaveBeenLastCalledWith(["cheerful"]);
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(none).toHaveAttribute("aria-pressed", "false");
    expect(within(picker).getByRole("button", { name: "楽しく" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.focus(within(picker).getByRole("button", { name: "楽しく" }));
    const bubble = await screen.findByRole("group", { name: "楽しくの細かい種類" });
    await user.click(within(bubble).getByRole("button", { name: "元気に" }));
    expect(onChange).toHaveBeenLastCalledWith(["cheerful", "cheerful, animated"]);
    expect(onChange).toHaveBeenCalledTimes(2);
    expect(label()).toHaveTextContent("（楽しく）（元気に）");
    await user.click(within(picker).getByRole("button", { name: "指定なし" }));
    expect(onChange).toHaveBeenLastCalledWith([]);
    expect(label()).toHaveTextContent("（指定なし）");
    expect(screen.getByTestId("body")).toHaveTextContent("本文");
  });

  it("lists a stored sound tag under カスタム so it can be removed", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness initial={["soft breathy giggle"]} onChange={onChange} />);
    const picker = await open(user);
    await user.click(within(picker).getByRole("button", { name: "soft breathy giggle" }));
    expect(onChange).toHaveBeenCalledExactlyOnceWith([]);
  });

  it("removes a chosen item by clicking it again", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness initial={["cheerful"]} onChange={onChange} />);
    const picker = await open(user);
    await user.click(within(picker).getByRole("button", { name: "楽しく" }));
    expect(onChange).toHaveBeenCalledExactlyOnceWith([]);
  });
});

describe("BaseDeliveryPicker custom values", () => {
  const openCustom = async (user: ReturnType<typeof userEvent.setup>, picker: HTMLElement) => {
    await user.click(within(picker).getByRole("button", { name: "カスタム..." }));
    return within(picker).getByPlaceholderText("英語で入力（例: calm, gentle）");
  };

  it("keeps a refused draft verbatim and saves nothing", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const picker = await open(user);
    const field = await openCustom(user, picker);
    await user.type(field, "Angry{Enter}");
    expect(field).toHaveValue("Angry");
    expect(within(picker).getByRole("alert")).toHaveTextContent("英語の小文字・数字・空白・カンマ・アポストロフィ・ハイフンで、2〜80文字にしてください。");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("appends a valid value on Enter and clears the field, then lists it for removal", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const picker = await open(user);
    const field = await openCustom(user, picker);
    await user.type(field, "angry, cold{Enter}");
    expect(onChange).toHaveBeenCalledExactlyOnceWith(["angry, cold"]);
    expect(field).toHaveValue("");
    expect(within(picker).getByText("カスタム")).toBeInTheDocument();
    await user.click(within(picker).getByRole("button", { name: "angry, cold" }));
    expect(onChange).toHaveBeenLastCalledWith([]);
  });

  it("adds with the 追加 button too, and refuses a duplicate", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness initial={["gentle"]} onChange={onChange} />);
    const picker = await open(user);
    const field = await openCustom(user, picker);
    await user.type(field, "gentle");
    await user.click(within(picker).getByRole("button", { name: "追加" }));
    expect(within(picker).getByRole("alert")).toHaveTextContent("すでに選ばれています。");
    expect(field).toHaveValue("gentle");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("shows a too-long error from a chip click under the chip rows, not under the field", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness initial={["a".repeat(78)]} onChange={onChange} />);
    const picker = await open(user);
    await user.click(within(picker).getByRole("button", { name: "楽しく" }));
    const alert = within(picker).getByRole("alert");
    expect(alert).toHaveTextContent("組み合わせが長すぎます。選ぶ項目を減らしてください。");
    expect(alert.nextElementSibling?.textContent).toContain("カスタム...");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("refuses a combination over 80 characters with no change", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness initial={["a".repeat(40)]} onChange={onChange} />);
    const picker = await open(user);
    const field = await openCustom(user, picker);
    await user.type(field, "b".repeat(40) + "{Enter}");
    expect(within(picker).getByRole("alert")).toHaveTextContent("組み合わせが長すぎます。選ぶ項目を減らしてください。");
    expect(onChange).not.toHaveBeenCalled();
    expect(field).toHaveValue("b".repeat(40));
    expect(field.parentElement?.nextElementSibling).toBe(within(picker).getByRole("alert"));
  });
});
