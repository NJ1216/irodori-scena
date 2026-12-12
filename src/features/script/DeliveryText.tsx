import { parenthesizedLabels } from "../expression/deliveryVocabulary";

/** One delivery tag drawn as gold italic text in the line body. It is atomic like a chip: not editable, and data-raw stays the only source of truth. */
export function DeliveryText({ raw, labels, hover }: { raw: string; labels: string[]; hover: string }) {
  return (
    <span className="line-delivery-text" contentEditable={false} suppressContentEditableWarning data-raw={raw} data-kind="delivery" data-scena-tooltip={hover}>
      {parenthesizedLabels(labels)}
    </span>
  );
}
