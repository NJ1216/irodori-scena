import { describe, expect, it } from "vitest";
import { ttsModelLabel } from "./ttsModelLabel";

describe("ttsModelLabel", () => {
  it("names the v5 Small revision instead of showing its hash", () => {
    expect(ttsModelLabel("c3d7e80b0a139367c55c366b1b66106fed10ba06")).toBe("v5 Small");
  });

  it("keeps the short revision for an unknown model and nothing for a missing one", () => {
    expect(ttsModelLabel("0123456789abcdef0123456789abcdef01234567")).toBe("revision 01234567");
    expect(ttsModelLabel(undefined)).toBeNull();
  });
});
