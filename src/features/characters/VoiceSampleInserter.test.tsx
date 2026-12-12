import { fireEvent, render, screen } from "@testing-library/react";
import { useRef, useState, type ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { ModelCapabilitiesContext } from "../shared/ModelCapabilitiesContext";
import { VoiceSampleInserter } from "./VoiceSampleInserter";

const capabilities = (expressionControl: "emoji" | "tags") => ({ expressionControl, captionKind: expressionControl === "tags" ? ("voice+style" as const) : ("single" as const), cfgScales: [] });
const inMode = (mode: "emoji" | "tags", children: ReactNode) => <ModelCapabilitiesContext.Provider value={{ capabilities: capabilities(mode), selection: undefined }}>{children}</ModelCapabilitiesContext.Provider>;

function Harness({ initial }: { initial: string }) {
  const [text, setText] = useState(initial);
  const input = useRef<HTMLTextAreaElement>(null);
  return (
    <>
      <textarea aria-label="試聴台詞" ref={input} value={text} onChange={(event) => setText(event.target.value)} />
      <VoiceSampleInserter input={input} onText={setText} />
    </>
  );
}

function open(initial: string, selection: [number, number]) {
  const view = render(<Harness initial={initial} />);
  const textarea = screen.getByLabelText("試聴台詞") as HTMLTextAreaElement;
  textarea.setSelectionRange(selection[0], selection[1]);
  return { view, textarea };
}

describe("VoiceSampleInserter", () => {
  it("shows the emoji inserter on emoji models and inserts at the caret", () => {
    const { textarea } = open("こんにちは", [2, 2]);
    expect(screen.getByText("表情EMOJIを挿入")).toBeTruthy();
    const details = document.querySelector("details.voice-sample-emoji-inserter") as HTMLDetailsElement;
    fireEvent.click(details.querySelector(".emoji-palette button") as HTMLButtonElement);
    expect(textarea.value.startsWith("こん")).toBe(true);
    expect(textarea.value.length).toBeGreaterThan("こんにちは".length);
  });

  it("shows the tag inserter on tag models: delivery tags go in at the caret", () => {
    render(inMode("tags", <Harness initial="こんにちは" />));
    const textarea = screen.getByLabelText("試聴台詞") as HTMLTextAreaElement;
    textarea.setSelectionRange(2, 2);
    expect(screen.getByText("表情タグを挿入")).toBeTruthy();
    expect(screen.queryByText("表情EMOJIを挿入")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "落ち着いて" }));
    expect(textarea.value).toBe("こん[calm]にちは");
  });

  it("wraps the selection for a scope tag", () => {
    render(inMode("tags", <Harness initial="こんにちは" />));
    const textarea = screen.getByLabelText("試聴台詞") as HTMLTextAreaElement;
    textarea.setSelectionRange(0, 2);
    fireEvent.click(screen.getByRole("tab", { name: "範囲" }));
    fireEvent.click(screen.getByRole("button", { name: "ささやき" }));
    expect(textarea.value).toBe("<whisper>こん</whisper>にちは");
  });

  it("puts an empty pair at the caret when nothing is selected", () => {
    render(inMode("tags", <Harness initial="こんにちは" />));
    const textarea = screen.getByLabelText("試聴台詞") as HTMLTextAreaElement;
    textarea.setSelectionRange(2, 2);
    fireEvent.click(screen.getByRole("tab", { name: "範囲" }));
    fireEvent.click(screen.getByRole("button", { name: "ささやき" }));
    expect(textarea.value).toBe("こん<whisper></whisper>にちは");
  });

  it("leaves the text unchanged when the same scope would nest", () => {
    render(inMode("tags", <Harness initial="<whisper>こんにちは</whisper>" />));
    const textarea = screen.getByLabelText("試聴台詞") as HTMLTextAreaElement;
    textarea.setSelectionRange(9, 11);
    fireEvent.click(screen.getByRole("tab", { name: "範囲" }));
    fireEvent.click(screen.getByRole("button", { name: "ささやき" }));
    expect(textarea.value).toBe("<whisper>こんにちは</whisper>");
  });
});
