import { useCallback, useMemo, useState } from "react";
import { baseDeliveryLabels, parenthesizedLabels, storedBaseDelivery, TAG_LIST_GAP } from "../expression/deliveryVocabulary";
import { BASE_DELIVERY_TEXTS } from "../expression/expressionTexts";
import { BaseDeliveryPicker } from "./BaseDeliveryPicker";

/**
 * A line's base delivery, drawn like a body delivery tag in front of the first character: gold （A）（B） when set, zero width when empty with a faint （指定なし） that
 * expands on row hover or focus. It is rendered beside the editable element (never inside it), so it adds no characters to the raw text. It opens the picker.
 */
export function BaseDeliveryLabel({ values: stored, disabled, onChange }: { values?: unknown; disabled: boolean; onChange: (next: string[]) => void }) {
  const values = useMemo(() => storedBaseDelivery(stored), [stored]);
  const [open, setOpen] = useState(false);
  const [button, setButton] = useState<HTMLButtonElement | null>(null);
  const close = useCallback(() => setOpen(false), []);
  const empty = values.length === 0;
  const labelList = baseDeliveryLabels(values);
  const labels = labelList.join(TAG_LIST_GAP);
  return (
    <>
      <button
        ref={setButton}
        type="button"
        className={`base-delivery-label${empty ? " is-empty" : ""}`}
        disabled={disabled}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={BASE_DELIVERY_TEXTS.labelName(empty ? BASE_DELIVERY_TEXTS.none : labels)}
        data-scena-tooltip={empty ? undefined : BASE_DELIVERY_TEXTS.labelTooltip(values.join(", "))}
        onClick={() => setOpen((current) => !current)}
      >
        <span className="base-delivery-label-text">{empty ? BASE_DELIVERY_TEXTS.unset : parenthesizedLabels(labelList)}</span>
      </button>
      {open && button && <BaseDeliveryPicker values={values} anchor={button} onChange={onChange} onClose={close} />}
    </>
  );
}
