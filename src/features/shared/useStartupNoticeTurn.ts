import { useEffect, useState } from "react";

const DIALOG_SELECTOR = '[role="dialog"], [aria-modal="true"], .modal-backdrop, [data-studio-dialog-loading]';

// A startup dialog may open only after no other dialog has been on screen for a moment,
// and stays open until it stops wanting the turn (dismissed or unmounted).
export function useStartupNoticeTurn(wants: boolean): boolean {
  const [turn, setTurn] = useState(false);
  useEffect(() => {
    if (!wants) return;
    let timer: ReturnType<typeof setTimeout>;
    const schedule = () => {
      clearTimeout(timer);
      // Allow sibling lazy dialogs and the first-run guide to commit first.
      timer = setTimeout(() => {
        if (!document.querySelector(DIALOG_SELECTOR)) setTurn(true);
      }, 100);
    };
    const observer = new MutationObserver(schedule);
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["role", "aria-modal"] });
    schedule();
    return () => {
      clearTimeout(timer);
      observer.disconnect();
    };
  }, [wants]);
  return wants && turn;
}
