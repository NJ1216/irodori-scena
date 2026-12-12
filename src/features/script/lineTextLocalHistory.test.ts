import { describe, expect, it } from "vitest";
import { groupHistoryRecords, LineTextLocalHistory } from "./lineTextLocalHistory";

const snapshot = (text: string) => ({ text, pronunciations: [] });

describe("LineTextLocalHistory", () => {
  it("clears redo after a new edit", () => {
    const history = new LineTextLocalHistory(snapshot("a"));
    history.record(snapshot("ab"), 1, 2);
    expect(history.undo()?.text).toBe("a");
    history.record(snapshot("ac"), 1, 2);
    expect(history.redo()).toBeNull();
  });

  it("discards stale history after an external replacement", () => {
    const history = new LineTextLocalHistory(snapshot("a"));
    history.record(snapshot("ab"), 1, 2);
    history.sync(snapshot("server"));
    expect(history.undo()).toBeNull();
  });

  it("undoes records made inside a group in one step", () => {
    const history = new LineTextLocalHistory(snapshot("abc"));
    groupHistoryRecords(() => {
      history.record(snapshot("abc</x>"), 3, 3);
      history.record(snapshot("<x>abc</x>"), 3, 3);
    });
    expect(history.undo()?.text).toBe("abc");
    expect(history.undo()).toBeNull();
    expect(history.redo()?.text).toBe("<x>abc</x>");
  });

  it("leaves no entry when a group ends where it began", () => {
    const history = new LineTextLocalHistory(snapshot("abc"));
    groupHistoryRecords(() => {
      history.record(snapshot("abc</x>"), 3, 3);
      history.record(snapshot("abc"), 3, 3);
    });
    expect(history.undo()).toBeNull();
  });
});
