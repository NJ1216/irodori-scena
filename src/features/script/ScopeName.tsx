import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { EXPRESSION_ENTRIES } from "../expression/expressionCatalog";
import { clampToViewport } from "../shared/viewportPosition";
import { usePopoverDismiss } from "../shared/usePopoverDismiss";

const SCOPES = EXPRESSION_ENTRIES.filter((entry) => entry.kind === "scope");

/** Viewport coordinates of the band's first character, the top of the visible script area, and the editor's horizontal bounds. */
export type ScopeNameAnchor = { scope: string; left: number; top: number; bottom: number; clipTop: number; boundLeft: number; boundRight: number };
export type ScopeNameProps = { anchor: ScopeNameAnchor; blocked: ReadonlySet<string>; onChange: (scope: string) => void; onUnwrap: () => void };

/** The tag and its menu are pointer helpers only: pressing them must neither move the caret nor take focus from the line text. */
const keepEditorFocus = { onMouseDown: (event: { preventDefault: () => void }) => event.preventDefault(), onPointerDown: (event: { stopPropagation: () => void }) => event.stopPropagation() };

type MenuAnchor = { left: number; top: number; bottom: number; clipTop: number; below: boolean };

function ScopeMenu({ scope, blocked, anchor, onPick, onClose }: { scope: string; blocked: ReadonlySet<string>; anchor: MenuAnchor; onPick: (scope: string) => void; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState({ left: anchor.left, top: anchor.bottom + 4 });
  useLayoutEffect(() => {
    const bounds = ref.current?.getBoundingClientRect();
    if (!bounds) return;
    // Above the tag when there is room (so the caret line stays visible), otherwise below it.
    const above = !anchor.below && anchor.top - bounds.height - 4 >= anchor.clipTop;
    const top = above ? anchor.top - bounds.height - 4 : anchor.bottom + 4;
    setPosition(clampToViewport(anchor.left, top, bounds, 8));
  }, [anchor]);
  usePopoverDismiss(onClose, [ref], { escape: true });
  return createPortal(
    <div ref={ref} className="line-context-menu scope-name-menu" role="menu" style={position} {...keepEditorFocus}>
      {SCOPES.map((entry) => {
        const current = entry.tag === scope;
        return (
          <button key={entry.tag} type="button" role="menuitemradio" aria-checked={current} disabled={current || blocked.has(entry.tag)} onClick={() => onPick(entry.tag)}>
            <span>{entry.label}</span>
          </button>
        );
      })}
    </div>,
    document.body,
  );
}

/** The scope's name tag: shown above the start of the band the caret is in. The name opens the change menu; the cross removes the markers and keeps the text. */
export function ScopeName({ anchor, blocked, onChange, onUnwrap }: ScopeNameProps) {
  const tag = useRef<HTMLDivElement>(null);
  const name = useRef<HTMLButtonElement>(null);
  const [below, setBelow] = useState(false);
  const [left, setLeft] = useState(anchor.left);
  const [menu, setMenu] = useState<MenuAnchor | null>(null);
  const entry = SCOPES.find((item) => item.tag === anchor.scope);
  useLayoutEffect(() => {
    const size = tag.current;
    // Above the range start unless there is no room for the tag there; kept inside the editor's width and the window.
    setBelow(anchor.top - (size?.offsetHeight ?? 0) < anchor.clipTop);
    const right = Math.min(anchor.boundRight, window.innerWidth - 8);
    setLeft(Math.max(Math.min(anchor.boundLeft, right), Math.min(anchor.left, right - (size?.offsetWidth ?? 0))));
  }, [anchor]);
  const colors = { "--scope-name-bg": `var(--scena-expression-${entry?.colorKey ?? "neutral"}-bg)`, "--scope-name-fg": `var(--scena-expression-${entry?.colorKey ?? "neutral"}-fg)`, "--scope-name-border": `var(--scena-expression-${entry?.colorKey ?? "neutral"}-border)` } as CSSProperties;
  const place: CSSProperties = below ? { left, top: anchor.bottom } : { left, bottom: window.innerHeight - anchor.top };
  return (
    <>
      {createPortal(
        <div ref={tag} className="scope-name" data-placement={below ? "below" : "above"} data-scope={anchor.scope} style={{ ...place, ...colors }} {...keepEditorFocus}>
          <button
            ref={name}
            type="button"
            className="scope-name-label"
            tabIndex={-1}
            aria-haspopup="menu"
            aria-expanded={menu !== null}
            onClick={() => {
              const rect = tag.current?.getBoundingClientRect();
              setMenu(menu || !rect ? null : { left: rect.left, top: rect.top, bottom: rect.bottom, clipTop: anchor.clipTop, below });
            }}
          >
            {entry?.label ?? anchor.scope}
          </button>
          <button type="button" className="scope-name-close" tabIndex={-1} aria-label="範囲を解除" onClick={onUnwrap}>
            ×
          </button>
        </div>,
        document.body,
      )}
      {menu && (
        <ScopeMenu
          scope={anchor.scope}
          blocked={blocked}
          anchor={menu}
          onClose={() => setMenu(null)}
          onPick={(scope) => {
            setMenu(null);
            onChange(scope);
          }}
        />
      )}
    </>
  );
}
