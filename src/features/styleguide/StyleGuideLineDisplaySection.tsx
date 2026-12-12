import { AnnotatedText } from "../script/AnnotatedText";
import { BaseDeliveryLabel } from "../script/BaseDeliveryLabel";
import { Card, Section } from "./StyleGuideParts";

const noop = () => {};

const CHIP_LINE = "[calm]落ち着いて [soft breathy giggle]くすくす [pause][sniffle]二つ続く [pause][sniffle][yawning]三つ以上 [wry smile]知らないタグ";
const BAND_LINE = "<whisper>ささやき</whisper> <soft>静かに</soft> <slow>ゆっくり</slow> <fast>速く</fast> <forceful>声を張って</forceful> <emphasis>強調して</emphasis> <stress>強く</stress>";
const OTHER_LINE = "😊絵文字は薄く [ソフト]はタグではない <whisper>入れ子の<slow>外側と内側</slow></whisper>";

const SCOPES = [
  { tag: "whisper", label: "ささやき" },
  { tag: "soft", label: "静かに" },
  { tag: "slow", label: "ゆっくり" },
];

const LINE_DISPLAY_TOKENS = [
  "--scena-line-chip-height",
  "--scena-line-chip-padding-start",
  "--scena-line-chip-padding-end",
  "--scena-line-chip-gap",
  "--scena-line-chip-margin",
  "--scena-line-chip-icon-size",
  "--scena-line-chip-offset",
  "--scena-line-chip-lift",
  "--scena-line-foreign-opacity",
  "--scena-delivery-text-color",
  "--scena-delivery-text-size",
  "--scena-base-delivery-picker-width",
  "--scena-base-delivery-gap",
  "--scena-base-delivery-empty-width",
  "--scena-scope-band-start",
  "--scena-scope-band-end",
  "--scena-scope-band-nested-start",
  "--scena-scope-band-padding",
  "--scena-scope-band-radius",
  "--scena-scope-quiet-color",
  "--scena-scope-whisper-size",
  "--scena-scope-slow-spacing",
  "--scena-scope-fast-spacing",
  "--scena-scope-stress-size",
  "--scena-scope-name-font-size",
  "--scena-scope-name-padding-block",
  "--scena-scope-name-padding-inline",
  "--scena-scope-name-gap",
  "--scena-scope-name-close-size",
  "--scena-scope-name-menu-min-width",
] as const;

function LineSample({ id, text }: { id: string; text: string }) {
  return (
    <div className="line-text-editor styleguide-line-sample" data-testid={id}>
      <AnnotatedText text={text} values={[]} expressionControl="tags" onEditRuby={noop} />
    </div>
  );
}

/** A base delivery label in front of body text, as in a line: the label floats inside the editor wrap and the text flows after it. */
function BaseDeliverySample({ values }: { values: string[] }) {
  return (
    <div className="line-text-editor-wrap">
      <BaseDeliveryLabel values={values} disabled={false} onChange={noop} />
      <div className="line-text-editor styleguide-line-sample">こんにちは、今日はいい天気ですね。</div>
    </div>
  );
}

/** The scope name tag and its menu in their drawn form. The real ones are fixed to the viewport, so the catalog draws them in the page flow. */
function StaticScopeName() {
  const current = "whisper";
  const colors = { "--scope-name-bg": "var(--scena-expression-blue-bg)", "--scope-name-fg": "var(--scena-expression-blue-fg)", "--scope-name-border": "var(--scena-expression-blue-border)" } as React.CSSProperties;
  return (
    <div className="styleguide-static-overlay">
      <div className="scope-name" data-placement="above" data-scope={current} style={colors} data-testid="styleguide-scope-name">
        <button type="button" className="scope-name-label" aria-haspopup="menu" aria-expanded="true">
          ささやき
        </button>
        <button type="button" className="scope-name-close" aria-label="範囲を解除">
          ×
        </button>
      </div>
      <div className="line-context-menu scope-name-menu" role="menu">
        {SCOPES.map((scope) => (
          <button key={scope.tag} type="button" role="menuitemradio" aria-checked={scope.tag === current} disabled={scope.tag === current}>
            <span>{scope.label}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function LineDisplaySection() {
  return (
    <Section id="line-display" title="行内の表示" source="expression-text.css">
      <div className="styleguide-grid is-single">
        <Card>
          <h3>チップ</h3>
          <LineSample id="styleguide-line-chips" text={CHIP_LINE} />
        </Card>
        <Card>
          <h3>行頭の基本の話し方（上: 設定済み、下: 未設定のhover表示）</h3>
          <div className="line-card styleguide-base-delivery-samples" data-testid="styleguide-base-delivery">
            <BaseDeliverySample values={["calm, measured narration"]} />
            <BaseDeliverySample values={[]} />
          </div>
        </Card>
        <Card>
          <h3>範囲</h3>
          <LineSample id="styleguide-line-bands" text={BAND_LINE} />
          <LineSample id="styleguide-line-other" text={OTHER_LINE} />
        </Card>
        <Card>
          <h3>範囲名</h3>
          <StaticScopeName />
          <div className="styleguide-actions">
            {LINE_DISPLAY_TOKENS.map((token) => (
              <code key={token}>{token}</code>
            ))}
          </div>
        </Card>
      </div>
    </Section>
  );
}
