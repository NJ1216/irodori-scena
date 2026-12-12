import type { ButtonHTMLAttributes, CSSProperties, ReactNode } from "react";

type Props = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "color" | "onClick" | "children"> & {
  label: string;
  /** Family colour key; resolves to --scena-expression-<key>-bg/-fg/-border. */
  colorKey: string;
  icon?: ReactNode;
  iconOnly?: boolean;
  onClick: () => void;
};

export function Chip({ label, colorKey, icon, iconOnly = false, onClick, className, style, ...rest }: Props) {
  const colors = {
    "--chip-bg": `var(--scena-expression-${colorKey}-bg)`,
    "--chip-fg": `var(--scena-expression-${colorKey}-fg)`,
    "--chip-border": `var(--scena-expression-${colorKey}-border)`,
    ...style,
  } as CSSProperties;
  const classes = ["expression-chip", iconOnly ? "is-icon-only" : "", className ?? ""].filter(Boolean).join(" ");
  return (
    <button {...rest} type="button" className={classes} style={colors} data-color-key={colorKey} aria-label={iconOnly ? label : rest["aria-label"]} onClick={onClick}>
      {icon ? (
        <span className="expression-chip-icon" aria-hidden="true">
          {icon}
        </span>
      ) : null}
      {iconOnly ? null : label}
    </button>
  );
}
