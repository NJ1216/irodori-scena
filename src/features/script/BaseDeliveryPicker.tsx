import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { Chip } from "../shared/Chip";
import { EXPRESSION_ENTRIES, vocabularyOf, type VocabularyEntry } from "../expression/expressionCatalog";
import { ExpressionFamilyRows } from "../expression/ExpressionFamilyRows";
import { BASE_DELIVERY_TEXTS } from "../expression/expressionTexts";
import { VARIANT_BUBBLE_ATTRIBUTE, isInsideVariantBubble } from "../expression/useVariantBubble";
import { measureBox, placeBesideAnchor, type BoxPlacement } from "../shared/viewportPosition";
import { addCustomBaseDelivery, toggleBaseDelivery, type SelectionResult } from "./baseDeliverySelection";

const VIEWPORT_MARGIN = 8;
const ANCHOR_GAP = 4;
const DELIVERY_ENTRIES = EXPRESSION_ENTRIES.filter((entry) => entry.kind === "delivery");
/** Only delivery tags have a chip in the family rows; anything else (a typed or AI-proposed value, even a sound tag) is listed under カスタム. */
const DELIVERY_TAGS: ReadonlySet<string> = new Set(vocabularyOf("delivery").map((entry) => entry.tag));
const ERROR_TEXT = { pattern: BASE_DELIVERY_TEXTS.errorPattern, duplicate: BASE_DELIVERY_TEXTS.errorDuplicate, "too-long": BASE_DELIVERY_TEXTS.errorTooLong } as const;

/** Below the label, flipped above when there is no room, clamped inside the viewport, never over the label. */
function place(anchor: HTMLElement, picker: HTMLElement): BoxPlacement {
  return placeBesideAnchor(anchor.getBoundingClientRect(), measureBox(picker), { prefer: "below", align: "start", gap: ANCHOR_GAP, margin: VIEWPORT_MARGIN });
}

function usePlacement(anchor: HTMLElement, picker: React.RefObject<HTMLDivElement | null>, onGone: () => void, layoutKey: unknown) {
  const [placement, setPlacement] = useState<BoxPlacement | null>(null);
  useLayoutEffect(() => {
    const element = picker.current;
    if (!element) return;
    const update = () => (anchor.isConnected ? setPlacement(place(anchor, element)) : onGone());
    update();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [anchor, picker, onGone, layoutKey]);
  return placement;
}

/** Esc closes (a first Esc only closes an open variant bubble) and returns focus to the label; a press outside closes without moving focus. */
function useDismiss(root: React.RefObject<HTMLDivElement | null>, anchor: HTMLElement, onClose: () => void) {
  useEffect(() => {
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape" || document.querySelector(`[${VARIANT_BUBBLE_ATTRIBUTE}]`)) return;
      // The capture phase and stopImmediatePropagation keep this Esc from also reaching other Esc handlers.
      event.stopImmediatePropagation();
      anchor.focus();
      onClose();
    };
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!root.current?.contains(target) && !anchor.contains(target) && !isInsideVariantBubble(target)) onClose();
    };
    window.addEventListener("keydown", onKeyDown, true);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown, true);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [root, anchor, onClose]);
}

/** Arrow keys walk the picker's buttons in order (an item that has variants keeps ArrowDown for its bubble). */
function moveFocus(event: KeyboardEvent<HTMLDivElement>) {
  if (event.defaultPrevented || event.target instanceof HTMLInputElement) return;
  const step = event.key === "ArrowDown" || event.key === "ArrowRight" ? 1 : event.key === "ArrowUp" || event.key === "ArrowLeft" ? -1 : 0;
  if (!step) return;
  const buttons = [...event.currentTarget.querySelectorAll<HTMLElement>("button")];
  const index = buttons.indexOf(document.activeElement as HTMLElement);
  buttons[Math.max(0, Math.min(index + step, buttons.length - 1))]?.focus();
  event.preventDefault();
}

const ErrorText = ({ text }: { text: string }) => (
  <p role="alert" className="base-delivery-error">
    {text}
  </p>
);

type Props = { values: readonly string[]; anchor: HTMLElement; onChange: (next: string[]) => void; onClose: () => void };

/** Overlay for choosing the base delivery of one line; every choice is applied at once (one change per click). */
export function BaseDeliveryPicker({ values, anchor, onChange, onClose }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const [customOpen, setCustomOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<{ text: string; where: "field" | "rows" } | null>(null);
  const placement = usePlacement(anchor, root, onClose, `${customOpen}|${error?.text}|${values.length}`);
  useDismiss(root, anchor, onClose);
  const focused = useRef(false);
  useEffect(() => {
    // The picker is hidden until placed, and a hidden element cannot take focus.
    if (!placement || focused.current) return;
    focused.current = true;
    root.current?.querySelector<HTMLElement>("button")?.focus();
  }, [placement]);

  const apply = (result: SelectionResult, where: "field" | "rows"): boolean => {
    if ("error" in result) {
      setError({ text: ERROR_TEXT[result.error], where });
      return false;
    }
    setError(null);
    onChange(result.next);
    return true;
  };
  const customValues = values.filter((value) => !DELIVERY_TAGS.has(value));
  const submitDraft = () => {
    if (apply(addCustomBaseDelivery(values, draft), "field")) setDraft("");
  };
  const chip = (entry: VocabularyEntry, itemProps = {}) => <Chip {...itemProps} key={entry.tag} label={entry.label} colorKey={entry.colorKey} onClick={() => apply(toggleBaseDelivery(values, entry.tag), "rows")} />;
  const style: CSSProperties = placement ? { left: placement.left, top: placement.top, maxHeight: placement.maxHeight } : { visibility: "hidden" };

  return createPortal(
    <div ref={root} role="dialog" aria-labelledby={titleId} className="base-delivery-picker" style={style} onKeyDown={moveFocus}>
      <strong id={titleId} className="base-delivery-title">
        {BASE_DELIVERY_TEXTS.title}
      </strong>
      <button type="button" className="base-delivery-none" aria-pressed={values.length === 0} onClick={() => values.length > 0 && apply({ next: [] }, "rows")}>
        {BASE_DELIVERY_TEXTS.none}
      </button>
      <ExpressionFamilyRows entries={DELIVERY_ENTRIES} renderItem={chip} pressed={(entry) => values.includes(entry.tag)} />
      {error?.where === "rows" && <ErrorText text={error.text} />}
      <div className="expression-family-row">
        {customValues.length > 0 && <span className="expression-family-label base-delivery-custom-label">{BASE_DELIVERY_TEXTS.customHeading}</span>}
        <div className="expression-chip-flow">
          {customValues.map((value) => (
            <Chip key={value} label={value} colorKey="neutral" aria-pressed onClick={() => apply(toggleBaseDelivery(values, value), "rows")} />
          ))}
          <button type="button" className="base-delivery-custom-open" aria-expanded={customOpen} onClick={() => setCustomOpen(true)}>
            {BASE_DELIVERY_TEXTS.customOpen}
          </button>
        </div>
      </div>
      {customOpen && (
        <div className="base-delivery-custom-field">
          <input
            type="text"
            value={draft}
            placeholder={BASE_DELIVERY_TEXTS.customPlaceholder}
            aria-label={BASE_DELIVERY_TEXTS.customHeading}
            autoFocus
            onChange={(event) => {
              setDraft(event.target.value);
              setError(null);
            }}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
              event.preventDefault();
              submitDraft();
            }}
          />
          <button type="button" onClick={submitDraft}>
            {BASE_DELIVERY_TEXTS.customAdd}
          </button>
        </div>
      )}
      {error?.where === "field" && <ErrorText text={error.text} />}
    </div>,
    document.body,
  );
}
