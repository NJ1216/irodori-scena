import { fireEvent, render, screen } from "@testing-library/react";
import { useRef } from "react";
import { describe, expect, it, vi } from "vitest";
import { usePopoverDismiss } from "./usePopoverDismiss";

function Harness({ onClose, enabled = true, escape = false }: { onClose: () => void; enabled?: boolean; escape?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  usePopoverDismiss(onClose, [ref, ".extra-region"], { enabled, escape });
  return (
    <div>
      <div ref={ref} data-testid="inside">
        <button type="button">inside</button>
      </div>
      <div className="extra-region">
        <span data-testid="extra">extra</span>
      </div>
      <span data-testid="outside">outside</span>
    </div>
  );
}

describe("usePopoverDismiss", () => {
  it("closes on a pointer press outside every region only", () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    fireEvent.pointerDown(screen.getByRole("button", { name: "inside" }));
    fireEvent.pointerDown(screen.getByTestId("extra"));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.pointerDown(screen.getByTestId("outside"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on Escape only when asked to", () => {
    const onClose = vi.fn();
    const { rerender } = render(<Harness onClose={onClose} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    rerender(<Harness onClose={onClose} escape />);
    fireEvent.keyDown(document, { key: "Enter" });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("does nothing while disabled and uses the latest callback", () => {
    const first = vi.fn();
    const second = vi.fn();
    const { rerender } = render(<Harness onClose={first} enabled={false} />);
    fireEvent.pointerDown(screen.getByTestId("outside"));
    expect(first).not.toHaveBeenCalled();
    rerender(<Harness onClose={second} />);
    fireEvent.pointerDown(screen.getByTestId("outside"));
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });
});
