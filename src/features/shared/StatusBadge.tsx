import type { ReactNode } from "react";

export type StatusBadgeTone = "new";

type Props = {
  tone: StatusBadgeTone;
  children: ReactNode;
  className?: string;
};

/** Short, non-interactive status label placed right after a title. Read by screen readers as part of the title. */
export function StatusBadge({ tone, children, className }: Props) {
  return <span className={["status-badge", `is-${tone}`, className ?? ""].filter(Boolean).join(" ")}>{children}</span>;
}
