import { useState } from "react";
import { ExpressionTagPalette } from "../expression/ExpressionTagPalette";
import { Chip } from "../shared/Chip";
import { SearchField } from "../shared/SearchField";
import { SegmentedTabs } from "../shared/SegmentedTabs";
import { EXPRESSION_TEXTS } from "../expression/expressionTexts";
import { Card, Section } from "./StyleGuideParts";

const TABS = [
  { id: "delivery", label: "表情" },
  { id: "sound", label: "音" },
  { id: "scope", label: "範囲" },
] as const;

const PANEL_TOKENS = [
  "--scena-expression-panel-width",
  "--scena-expression-panel-height-expression",
  "--scena-expression-panel-height-sound",
  "--scena-expression-panel-height-scope",
  "--scena-expression-panel-viewport-gap",
  "--scena-expression-family-label-width",
  "--scena-expression-scope-label-voice",
  "--scena-expression-scope-label-speed",
  "--scena-expression-scope-label-strength",
  "--scena-expression-variant-bubble-max-width",
] as const;

const BUBBLE_VARIANTS = ["元気に", "陽気に", "生き生きと", "熱中して"] as const;

/** The open variant bubble in its drawn form. The real one is fixed to the viewport and opens on hover, so the catalog draws it in the page flow. */
function StaticVariantBubble() {
  return (
    <div className="expression-variant-bubble styleguide-static-bubble" role="group" aria-label={EXPRESSION_TEXTS.variantsOf("楽しく")} data-testid="styleguide-variant-bubble">
      {BUBBLE_VARIANTS.map((label) => (
        <Chip key={label} label={label} colorKey="cheerful" onClick={() => {}} />
      ))}
    </div>
  );
}

const SAMPLES = [
  { label: "落ち着いて", colorKey: "calm" },
  { label: "楽しく", colorKey: "cheerful" },
  { label: "照れて", colorKey: "shy" },
  { label: "驚いて", colorKey: "uneasy" },
  { label: "真剣に", colorKey: "serious" },
  { label: "怒って", colorKey: "anger" },
  { label: "悲しげに", colorKey: "sad" },
  { label: "間", colorKey: "neutral" },
  { label: "ささやき", colorKey: "blue" },
  { label: "速く", colorKey: "yellow" },
] as const;

export function ExpressionPrimitivesSection() {
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("delivery");
  const [query, setQuery] = useState("");
  return (
    <Section id="expression-primitives" title="表情パレットの部品" source="expression-primitives.css">
      <div className="styleguide-grid">
        <Card>
          <h3>タブ</h3>
          <SegmentedTabs tabs={[...TABS]} value={tab} onChange={setTab} ariaLabel="見本のタブ" />
        </Card>
        <Card>
          <h3>チップ</h3>
          <div className="styleguide-actions">
            {SAMPLES.map((sample) => (
              <Chip key={sample.colorKey} label={sample.label} colorKey={sample.colorKey} onClick={() => {}} />
            ))}
          </div>
        </Card>
        <Card>
          <h3>変種の吹き出し</h3>
          <StaticVariantBubble />
        </Card>
        <Card>
          <h3>検索</h3>
          <SearchField value={query} onChange={setQuery} ariaLabel="見本の検索" placeholder="さがす" />
        </Card>
      </div>
      <div className="styleguide-grid is-single">
        <Card>
          <h3>タグパレット</h3>
          <div className="styleguide-expression-palette">
            <ExpressionTagPalette onInsert={() => {}} onRefused={() => {}} />
          </div>
          <div className="styleguide-actions">
            {PANEL_TOKENS.map((token) => (
              <code key={token}>{token}</code>
            ))}
          </div>
        </Card>
      </div>
    </Section>
  );
}
