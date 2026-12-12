import { describe, expect, it } from "vitest";
import { errorMessage } from "./api-failure";

describe("errorMessage", () => {
  it("reads an Error's message", () => {
    expect(errorMessage(new TypeError("offline"))).toBe("offline");
  });
  it("reads the message of a plain object and falls back to the value as text", () => {
    expect(errorMessage({ message: "from a mock" })).toBe("from a mock");
    expect(errorMessage("plain text")).toBe("plain text");
    expect(errorMessage(null)).toBe("null");
    expect(errorMessage(undefined)).toBe("undefined");
  });
});
