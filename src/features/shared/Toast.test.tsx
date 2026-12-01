import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { Toast } from "./Toast";

it("is a polite, non-modal status region without a backdrop or focus move", () => {
  render(
    <>
      <button type="button">Studio</button>
      <Toast title="お知らせ" description="補足">
        <p>本文</p>
      </Toast>
    </>,
  );
  const region = screen.getByRole("status");
  expect(region).toHaveAttribute("aria-live", "polite");
  expect(region).not.toHaveAttribute("aria-modal");
  expect(region).toHaveAccessibleName("お知らせ");
  expect(document.querySelector(".modal-backdrop")).toBeNull();
  expect(region).not.toContainElement(document.activeElement as HTMLElement | null);
  expect(screen.getByText("補足")).toHaveClass("toast-description");
  expect(screen.getByText("本文")).toBeInTheDocument();
});

it("shows × only while it can be dismissed", () => {
  const onClose = vi.fn();
  const { rerender } = render(<Toast title="お知らせ" onClose={onClose} />);
  fireEvent.click(screen.getByRole("button", { name: "閉じる" }));
  expect(onClose).toHaveBeenCalledTimes(1);
  rerender(<Toast title="お知らせ" />);
  expect(screen.queryByRole("button", { name: "閉じる" })).toBeNull();
});
