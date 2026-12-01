import { useId, type ReactNode } from "react";

/**
 * A compact, non-modal notice pinned to the bottom-right corner, above the main-window footer and below modal dialogs.
 * It has no backdrop and never takes focus; omit onClose while the toast must not be dismissed.
 */
export function Toast({ title, description, onClose, closeLabel = "閉じる", children, actions }: { title: string; description?: string; onClose?: () => void; closeLabel?: string; children?: ReactNode; actions?: ReactNode }) {
  const titleId = useId();
  return (
    <aside className="toast" role="status" aria-live="polite" aria-labelledby={titleId}>
      <header className="toast-header">
        <strong id={titleId} className="toast-title">
          {title}
        </strong>
        {onClose && (
          <button type="button" className="toast-close" aria-label={closeLabel} onClick={onClose}>
            <span aria-hidden="true">×</span>
          </button>
        )}
      </header>
      {description && <p className="toast-description">{description}</p>}
      {children}
      {actions && <div className="toast-actions">{actions}</div>}
    </aside>
  );
}
