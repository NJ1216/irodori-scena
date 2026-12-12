import { describe, expect, it } from "vitest";
import { emptyVoiceDesign } from "./voiceDesign";
import { removeSelectRestatements, selectedOptionWords } from "./voiceDesignRestatement";

const selected = (changes: Partial<ReturnType<typeof emptyVoiceDesign>>) => ({ ...emptyVoiceDesign(), ...changes });

describe("removeSelectRestatements", () => {
  it("drops a segment that only restates the pitch", () => {
    expect(removeSelectRestatements("低い声。", selected({ pitch: "低い" }))).toBe("");
  });

  it("keeps a segment that adds real content or paraphrases", () => {
    expect(removeSelectRestatements("低めでよく通る声。", selected({ pitch: "低い" }))).toBe("低めでよく通る声。");
  });

  it("drops the restating segment with its delimiter and keeps the rest verbatim", () => {
    expect(removeSelectRestatements("落ち着いた話し方、少しかすれた声", selected({ style: "落ち着いた" }))).toBe("少しかすれた声");
    expect(removeSelectRestatements("少しかすれた声。低い声。語尾が柔らかい", selected({ pitch: "低い" }))).toBe("少しかすれた声。語尾が柔らかい");
  });

  it("removes the longest option first and each quality", () => {
    expect(removeSelectRestatements("透明感のある声、かすれた声質", selected({ qualities: ["透明感のある", "かすれた"] }))).toBe("");
    expect(removeSelectRestatements("やや低い声です", selected({ pitch: "やや低い" }))).toBe("");
  });

  it("changes nothing when nothing is selected", () => {
    expect(removeSelectRestatements("低い声。", emptyVoiceDesign())).toBe("低い声。");
  });

  it("keeps the other words of a pure-filler segment only when it has no selected word", () => {
    expect(removeSelectRestatements("穏やかな声。静かな声", selected({ style: "穏やか" }))).toBe("静かな声");
  });

  it("splits at line breaks too and does not leave a dangling comma", () => {
    expect(removeSelectRestatements("ハスキーな声\n甘い響き", selected({ qualities: ["ハスキー"] }))).toBe("甘い響き");
    expect(removeSelectRestatements("甘い響き、低い声", selected({ pitch: "低い" }))).toBe("甘い響き");
  });

  it("lists the selected words longest first", () => {
    expect(selectedOptionWords(selected({ pitch: "低い", age: "20代", qualities: ["透明感のある"] }))[0]).toBe("透明感のある");
  });
});
