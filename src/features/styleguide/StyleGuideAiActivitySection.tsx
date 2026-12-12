import { useState } from "react";
import { AiActionButton, AiReceivingField } from "../shared/AiActivity";
import { useAiLanded, useAiRun } from "../shared/useAiRun";
import { Card, Section } from "./StyleGuideParts";

const sampleText = "放課後の教室で、ふたりが約束を思い出す。";

function wait(milliseconds: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const timer = window.setTimeout(resolve, milliseconds);
    signal?.addEventListener("abort", () => {
      window.clearTimeout(timer);
      reject(new DOMException("中止しました", "AbortError"));
    });
  });
}

/** Static states: idle, running (cancellable and not), disabled, and the receiving field. */
function AiActivityStates() {
  const none = () => undefined;
  return (
    <div className="styleguide-ai-activity" data-testid="styleguide-ai-activity">
      {(["idle", "running", "disabled"] as const).map((state) => (
        <div className="styleguide-ai-activity-row" key={state}>
          <span className="styleguide-ai-activity-state">{state === "idle" ? "待機" : state === "running" ? "実行中" : "ほかの処理中"}</span>
          <span className="draft-theme-actions">
            <AiActionButton className="button-ai draft-theme-action" running={state === "running"} disabled={state === "disabled"} onClick={none} onCancel={none}>
              ✦ アイディアを広げる
            </AiActionButton>
          </span>
          <AiActionButton className="button-ai" running={state === "running"} disabled={state === "disabled"} onClick={none} onCancel={none}>
            ✦ アイディアを広げる
          </AiActionButton>
          <span className="dictionary-section-actions styleguide-ai-activity-dictionary">
            <AiActionButton running={state === "running"} disabled={state === "disabled"} onClick={none}>
              読みを推測
            </AiActionButton>
          </span>
        </div>
      ))}
      <AiReceivingField busy={false}>
        <textarea aria-label="受け取る欄（待機）" defaultValue={sampleText} />
      </AiReceivingField>
      <AiReceivingField busy>
        <textarea aria-label="受け取る欄（実行中）" readOnly defaultValue={sampleText} />
      </AiReceivingField>
    </div>
  );
}

/** A working sample: the cancellable action lands after 14 s, the uncancellable one after 8 s. */
function AiActivityDemo() {
  const [text, setText] = useState(sampleText);
  const run = useAiRun<"expand" | "guess">();
  const landed = useAiLanded();
  const start = async (key: "expand" | "guess") => {
    const outcome = await run.run(key, (signal) => wait(key === "expand" ? 14_000 : 8_000, key === "expand" ? signal : undefined));
    if (outcome.cancelled) return;
    setText((current) => current + "窓の外では夕立が近づいている。");
    landed.pulse();
  };
  return (
    <div className="styleguide-ai-activity" data-testid="styleguide-ai-activity-demo">
      <div className="styleguide-ai-activity-row">
        <span className="draft-theme-actions">
          <AiActionButton className="button-ai draft-theme-action" running={run.runningKey === "expand"} disabled={run.running} onClick={() => void start("expand")} onCancel={run.cancel}>
            ✦ アイディアを広げる
          </AiActionButton>
        </span>
        <span className="dictionary-section-actions styleguide-ai-activity-dictionary">
          <AiActionButton running={run.runningKey === "guess"} disabled={run.running} onClick={() => void start("guess")}>
            読みを推測
          </AiActionButton>
        </span>
      </div>
      <AiReceivingField busy={run.running} landed={landed.landed}>
        <textarea aria-label="AIの結果を受け取る欄" value={text} readOnly={run.running} onChange={(event) => setText(event.currentTarget.value)} />
      </AiReceivingField>
    </div>
  );
}

export function AiActivitySection() {
  return (
    <Section id="ai-activity" title="AIの実行中表示" source="ai-activity.css">
      <p className="subtle">欄へ結果を書き込むAIボタン（テーマ／状況、要望の校正、読みを推測）の共通表示です。どの状態でもボタンの大きさは変わりません。実行中のボタンにカーソルを重ねると、中止できる操作だけ「✕ 中止」に変わります。</p>
      <div className="styleguide-grid styleguide-ai-activity-grid">
        <Card>
          <h3>状態</h3>
          <AiActivityStates />
        </Card>
        <Card>
          <h3>動作見本</h3>
          <AiActivityDemo />
        </Card>
      </div>
    </Section>
  );
}
