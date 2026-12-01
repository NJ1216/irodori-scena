import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";
import { APP_UPDATE_CHECK_KEY } from "../update/appUpdateSetting";
import { AppUpdateSetting } from "./AppUpdateSetting";

beforeEach(() => localStorage.clear());

it("reflects and persists the stored value", () => {
  localStorage.setItem(APP_UPDATE_CHECK_KEY, "false");
  render(<AppUpdateSetting />);
  expect(screen.getByRole("heading", { name: "アプリの更新" })).toBeInTheDocument();
  const box = screen.getByRole("checkbox", { name: "起動時に新しい版を確認する" });
  expect(box).not.toBeChecked();
  expect(box.closest("label")).toHaveClass("choice-option");
  fireEvent.click(box);
  expect(box).toBeChecked();
  expect(localStorage.getItem(APP_UPDATE_CHECK_KEY)).toBe("true");
});
