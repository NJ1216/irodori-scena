import type { RecommendedLlm, RecommendedLlmModel } from "../../api-llm";
import { approximateSize, type RecommendationState } from "./recommendedLlm";

const EXTERNAL_ADVICE = "品質を重視する場合は、外部のLLM（Anthropic など）との連携をおすすめします。";

type Props = { state: RecommendationState; busy: boolean; onDownload: (model: RecommendedLlmModel) => void; onOpenExternal?: () => void };

function Installed() {
  return (
    <p className="llm-recommendation-installed" role="status">
      追加済み
    </p>
  );
}

function ExternalButton({ onOpenExternal, busy }: { onOpenExternal?: () => void; busy: boolean }) {
  if (!onOpenExternal) return null;
  return (
    <button type="button" className="primary" disabled={busy} onClick={onOpenExternal}>
      外部LLMを設定する
    </button>
  );
}

function RecommendationBody({ value, busy, onDownload, onOpenExternal }: Omit<Props, "state"> & { value: RecommendedLlm }) {
  const model = value.model;
  if (model?.tier === "31b" || model?.tier === "26b-a4b" || model?.tier === "26b-a4b-72e") {
    return (
      <>
        <h3>この PC へのおすすめ</h3>
        <p>
          <strong>
            {model.displayName}（{approximateSize(model.downloadBytes)}）
          </strong>
        </p>
        <p>{model.tier === "31b" ? "いちばん品質の高い台本を書けます。そのぶん生成には時間がかかります。" : "台本づくりに十分な品質で動く見込みです。"}</p>
        <div className="llm-recommendation-actions">
          {model.installed ? (
            <Installed />
          ) : (
            <button type="button" className="primary" disabled={busy} onClick={() => onDownload(model)}>
              ダウンロード
            </button>
          )}
        </div>
      </>
    );
  }
  if (model?.tier === "e4b") {
    return (
      <>
        <h3>⚠ この PC で動くのは小さいモデルだけです</h3>
        <p>
          {model.displayName}（{approximateSize(model.downloadBytes)}）は動きますが、台本の内容の品質はかなり落ちます。{EXTERNAL_ADVICE}
        </p>
        <div className="llm-recommendation-actions">
          <ExternalButton onOpenExternal={onOpenExternal} busy={busy} />
          {model.installed ? (
            <Installed />
          ) : (
            <button type="button" className="secondary" disabled={busy} onClick={() => onDownload(model)}>
              E4Bをダウンロード
            </button>
          )}
        </div>
      </>
    );
  }
  return (
    <>
      <h3>この PC へのおすすめ</h3>
      <p>{EXTERNAL_ADVICE}</p>
      <div className="llm-recommendation-actions">
        <ExternalButton onOpenExternal={onOpenExternal} busy={busy} />
      </div>
    </>
  );
}

export function RecommendedLlmBox({ state, ...actions }: Props) {
  const warning = state.status === "ready" && state.value.model?.tier === "e4b";
  return (
    <section className={`surface-soft llm-recommendation${warning ? " is-warning" : ""}`} aria-label="この PC へのおすすめ">
      {state.status === "loading" && (
        <>
          <h3>この PC へのおすすめ</h3>
          <p className="subtle" role="status">
            この PC を確認しています…
          </p>
        </>
      )}
      {state.status === "error" && (
        <>
          <h3>この PC へのおすすめ</h3>
          <p className="warning-text" role="alert">
            おすすめを確認できませんでした。
          </p>
        </>
      )}
      {state.status === "ready" && <RecommendationBody value={state.value} {...actions} />}
    </section>
  );
}
