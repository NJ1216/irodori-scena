import { useState, type ReactNode } from "react";
import { DialogFooter, DialogHeader, ModalBackdrop } from "../shared/overlays";
import { confirmDestructiveAction, useDestructiveConfirmation } from "../shared/destructiveConfirmation";
import { errorMessage } from "../../api-failure";

/** A warning line announced to assistive technology; renders nothing for an empty message. */
function WarningMessage({ message }: { message: string }) {
  if (!message) return null;
  return (
    <p className="warning-text" role="alert">
      {message}
    </p>
  );
}

/** One installed runtime: its details (children) followed by the two-press removal button and any removal error. */
export function RuntimeRemovalSection({ confirmKey, confirmMessage, disabled = false, onRemove, children }: { confirmKey: string; confirmMessage: string; disabled?: boolean; onRemove: () => Promise<void>; children: ReactNode }) {
  const confirming = useDestructiveConfirmation(confirmKey);
  const [message, setMessage] = useState("");
  const remove = async () => {
    if (!confirmDestructiveAction(confirmKey, setMessage, confirmMessage, "削除")) return;
    try {
      await onRemove();
    } catch (error) {
      setMessage(errorMessage(error));
    }
  };
  return (
    <section className="llm-detail-section">
      {children}
      <button type="button" className={`danger${confirming ? " is-confirming" : ""}`} data-destructive-confirmation-key={confirmKey} disabled={disabled} onClick={() => void remove()}>
        {confirming ? "もう一度押して削除" : "実行基盤を削除"}
      </button>
      <WarningMessage message={message} />
    </section>
  );
}

/** The runtime-management dialog frame: header, scrolling body with its error line, and the close footer. */
export function RuntimeManagerDialog({ title, titleId, description, message, onClose, children }: { title: string; titleId: string; description: string; message: string; onClose: () => void; children: ReactNode }) {
  return (
    <ModalBackdrop onClose={onClose}>
      <section className="modal llm-setting-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <DialogHeader title={title} titleId={titleId} description={description} />
        <div className="dialog-form-fields">
          {children}
          <WarningMessage message={message} />
        </div>
        <DialogFooter>
          <button type="button" className="secondary" onClick={onClose}>
            閉じる
          </button>
        </DialogFooter>
      </section>
    </ModalBackdrop>
  );
}
