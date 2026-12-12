import { useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { useEmojiPaletteDrag, type DragPayload } from "../script/useEmojiPaletteDrag";
import { Chip } from "../shared/Chip";
import { SearchField } from "../shared/SearchField";
import { SegmentedTabs } from "../shared/SegmentedTabs";
import { EXPRESSION_ENTRIES, searchExpressions, type ExpressionEntry, type ExpressionKind, type VocabularyEntry } from "./expressionCatalog";
import { ExpressionFamilyRows } from "./ExpressionFamilyRows";
import { expressionIcon } from "./expressionIcons";
import { insertTagText } from "./expressionInsert";
import { EXPRESSION_TEXTS } from "./expressionTexts";

type TabId = "expression" | "sound" | "scope";
const KIND_OF_TAB: Record<TabId, ExpressionKind> = { expression: "delivery", sound: "sound", scope: "scope" };
const TABS = (Object.keys(KIND_OF_TAB) as TabId[]).map((id) => ({ id, label: EXPRESSION_TEXTS.tabs[id] }));

const SCOPE_LABEL_TONE: Record<string, string> = { 声の出し方: "voice", 速さ: "speed", 強さ: "strength" };

const payloadFor = (entry: VocabularyEntry): DragPayload => (entry.kind === "scope" ? { kind: "scope", scope: entry.tag } : { kind: "text", text: insertTagText(entry.tag) });

type Props = {
  onInsert: (entry: ExpressionEntry) => void;
  /** Called when a dropped scope would nest itself. */
  onRefused: () => void;
  /** Rendered at the right end of the header, after the search field (the pin button). */
  headerAction?: ReactNode;
  dragToScript?: boolean;
};

export function ExpressionTagPalette({ onInsert, onRefused, headerAction, dragToScript = false }: Props) {
  const [tab, setTab] = useState<TabId>("expression");
  const [query, setQuery] = useState("");
  const drag = useEmojiPaletteDrag(dragToScript, () => undefined, onRefused);
  const searching = query.trim() !== "";

  // Every chip shows its label; a chip has an icon only where final art exists.
  const chip = (entry: VocabularyEntry, itemProps: Partial<ButtonHTMLAttributes<HTMLButtonElement>> = {}) => (
    <Chip {...itemProps} key={entry.tag} label={entry.label} colorKey={entry.colorKey} icon={expressionIcon(entry.tag)} onMouseDown={(event) => event.preventDefault()} onClick={() => onInsert(entry)} {...drag.handlersFor(payloadFor(entry), entry.label)} />
  );

  const matches = searching ? searchExpressions(query) : [];
  const body = searching ? (
    matches.length === 0 ? (
      <p className="expression-empty">{EXPRESSION_TEXTS.searchEmpty}</p>
    ) : (
      <div data-testid="expression-tag-results">
        {TABS.map(({ id, label }) => {
          const items = matches.filter((entry) => entry.kind === KIND_OF_TAB[id]);
          return items.length === 0 ? null : (
            <section key={id} className="expression-scope-group">
              <h3>{label}</h3>
              <div className="expression-chip-flow">{items.map((entry) => chip(entry))}</div>
            </section>
          );
        })}
      </div>
    )
  ) : tab === "scope" ? (
    <ExpressionFamilyRows entries={EXPRESSION_ENTRIES.filter((entry) => entry.kind === "scope")} renderItem={chip} labelColor={(family) => `var(--scena-expression-scope-label-${SCOPE_LABEL_TONE[family]})`} />
  ) : (
    <ExpressionFamilyRows entries={EXPRESSION_ENTRIES.filter((entry) => entry.kind === KIND_OF_TAB[tab])} renderItem={chip} />
  );

  return (
    <div className="expression-tag-palette" data-testid="expression-tag-palette" data-tab={tab}>
      <header className="expression-tag-palette-header">
        <strong>{EXPRESSION_TEXTS.paletteTitle}</strong>
        <SearchField value={query} onChange={setQuery} ariaLabel={EXPRESSION_TEXTS.paletteTitle} placeholder={EXPRESSION_TEXTS.searchPlaceholder} />
        {headerAction}
      </header>
      <div className="expression-tag-palette-body">{body}</div>
      <div className="expression-tag-palette-tabs">
        <SegmentedTabs tabs={TABS} value={tab} onChange={setTab} ariaLabel={EXPRESSION_TEXTS.paletteTitle} />
      </div>
      {drag.overlay}
    </div>
  );
}
