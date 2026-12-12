import { useEffect, useId, useRef, useState } from "react";
import { FieldError } from "../shared/InlineValidation";
import { createPortal } from "react-dom";
import { InformationTip } from "../shared/InformationTip";
import type { VoiceDesign } from "./voiceDesign";
import { voiceDesignAges, voiceDesignGenders, voiceDesignPitches, voiceDesignQualities, voiceDesignStyles } from "./voiceDesign";

type Field = "age" | "gender" | "pitch" | "qualities" | "style" | "notes" | "styleNotes";
type Props = { value: VoiceDesign; suggested: Set<Field>; notesError?: string; styleNotesError?: string; expressionControl?: "emoji" | "tags"; onChange: (value: VoiceDesign, field: Field) => void };

function Menu({ anchor, children, onClose }: { anchor: HTMLElement; children: React.ReactNode; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const bounds = anchor.getBoundingClientRect();
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>("button, input")?.focus();
    const outside = (event: PointerEvent) => {
      if (!ref.current?.contains(event.target as Node) && !anchor.contains(event.target as Node)) onClose();
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [anchor, onClose]);
  return createPortal(
    <div
      ref={ref}
      className="voice-design-menu"
      style={{ left: bounds.left, top: Math.min(bounds.bottom + 4, window.innerHeight - 372), width: bounds.width }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          onClose();
          anchor.focus();
          return;
        }
        if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
        event.preventDefault();
        const items = [...(ref.current?.querySelectorAll<HTMLElement>("button, input") ?? [])];
        const index = items.indexOf(document.activeElement as HTMLElement);
        items[(index + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
      }}
    >
      {children}
    </div>,
    document.body,
  );
}

function SingleSelect({ label, value, options, suggested, className = "", onChange }: { label: string; value?: string; options: readonly string[]; suggested: boolean; className?: string; onChange: (value?: string) => void }) {
  const [open, setOpen] = useState(false);
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  const id = useId();
  return (
    <label className={`voice-design-select-field${className ? ` ${className}` : ""}${suggested ? " is-ai-suggested" : ""}`}>
      <span>{label}</span>
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={id}
        onClick={(event) => {
          setAnchor(event.currentTarget);
          setOpen((current) => !current);
        }}
        onKeyDown={(event) => {
          if (["ArrowDown", "ArrowUp", "Enter", " "].includes(event.key)) {
            event.preventDefault();
            setAnchor(event.currentTarget);
            setOpen(true);
          }
          if (event.key === "Escape") setOpen(false);
        }}
      >
        {value || "未選択"}
      </button>
      {open && anchor && (
        <Menu anchor={anchor} onClose={() => setOpen(false)}>
          <div id={id} role="listbox" tabIndex={-1}>
            <button
              type="button"
              role="option"
              aria-selected={!value}
              onClick={() => {
                onChange(undefined);
                setOpen(false);
              }}
            >
              <span>{!value ? "✓" : ""}</span>未選択
            </button>
            {options.map((option) => (
              <button
                type="button"
                role="option"
                aria-selected={value === option}
                key={option}
                onClick={() => {
                  onChange(option);
                  setOpen(false);
                }}
              >
                <span>{value === option ? "✓" : ""}</span>
                {option}
              </button>
            ))}
          </div>
        </Menu>
      )}
    </label>
  );
}

function QualitySelect({ value, suggested, className = "", onChange }: { value: string[]; suggested: boolean; className?: string; onChange: (value: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const [anchor, setAnchor] = useState<HTMLButtonElement | null>(null);
  return (
    <label className={`voice-design-select-field voice-design-quality-field${className ? ` ${className}` : ""}${suggested ? " is-ai-suggested" : ""}`}>
      <span>声質</span>
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={(event) => {
          setAnchor(event.currentTarget);
          setOpen((current) => !current);
        }}
        onKeyDown={(event) => {
          if (["ArrowDown", "ArrowUp", "Enter", " "].includes(event.key)) {
            event.preventDefault();
            setAnchor(event.currentTarget);
            setOpen(true);
          }
          if (event.key === "Escape") setOpen(false);
        }}
      >
        {value.length ? value.join("、") : "未選択"}
      </button>
      {open && anchor && (
        <Menu anchor={anchor} onClose={() => setOpen(false)}>
          <div role="listbox" aria-multiselectable="true" tabIndex={-1}>
            <button type="button" onClick={() => onChange([])}>
              <span>{value.length === 0 ? "✓" : ""}</span>選択を解除
            </button>
            {voiceDesignQualities.map((group) => (
              <section key={group.label}>
                <strong>{group.label}</strong>
                {group.values.map((option) => (
                  <label key={option}>
                    <input type="checkbox" checked={value.includes(option)} onChange={() => onChange(value.includes(option) ? value.filter((item) => item !== option) : [...value, option])} />
                    {option}
                  </label>
                ))}
              </section>
            ))}
          </div>
        </Menu>
      )}
    </label>
  );
}

type NotesFieldProps = { field: "notes" | "styleNotes"; label: string; placeholder: string; value: string; suggested: boolean; error: string; onChange: (value: string) => void };

function NotesField({ field, label, placeholder, value, suggested, error, onChange }: NotesFieldProps) {
  return (
    <label className={`voice-design-field voice-design-notes-field${suggested ? " is-ai-suggested" : ""}`}>
      <span>{label}</span>
      <textarea value={value} data-validation-field={field} aria-invalid={Boolean(error) || undefined} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} />
      <FieldError message={error} />
    </label>
  );
}

const styleNotesProps = { label: "話しぶりの追加要望", placeholder: "例: ゆっくり落ち着いて、語尾をやわらかく、はきはきと明るく" };

/**
 * v4.1 keeps one list under 追加要望・備考. v5 keeps the voice (who speaks) and the delivery (how it is spoken) apart
 * in two groups; a v4.1 form still shows 話しぶりの追加要望 when it holds text, so nothing hidden is sent.
 */
export function VoiceDesignForm({ value, suggested, notesError = "", styleNotesError = "", expressionControl = "emoji", onChange }: Props) {
  const set = <K extends keyof VoiceDesign>(key: K, next: VoiceDesign[K], field: Field) => onChange({ ...value, [key]: next }, field);
  const split = expressionControl === "tags";
  const styleNotes = value.styleNotes ?? "";
  // Once shown on v4.1 it stays until the dialog closes, so clearing the text never unmounts the focused field.
  const [styleNotesShown, setStyleNotesShown] = useState(false);
  if (styleNotes && !styleNotesShown) setStyleNotesShown(true);
  const styleSelect = (className?: string) => <SingleSelect label="話し方" value={value.style} options={voiceDesignStyles} suggested={suggested.has("style")} className={className} onChange={(next) => set("style", next, "style")} />;
  const styleNotesField = <NotesField field="styleNotes" {...styleNotesProps} value={styleNotes} suggested={suggested.has("styleNotes")} error={styleNotesError} onChange={(next) => set("styleNotes", next, "styleNotes")} />;
  const voiceFields = (
    <>
      <SingleSelect label="年齢" value={value.age} options={voiceDesignAges} suggested={suggested.has("age")} onChange={(next) => set("age", next, "age")} />
      <SingleSelect label="性別" value={value.gender} options={voiceDesignGenders} suggested={suggested.has("gender")} onChange={(next) => set("gender", next, "gender")} />
      <SingleSelect label="声の高さ" value={value.pitch} options={voiceDesignPitches} suggested={suggested.has("pitch")} onChange={(next) => set("pitch", next, "pitch")} />
      <QualitySelect value={value.qualities} suggested={suggested.has("qualities")} className={split ? "is-full-row" : ""} onChange={(next) => set("qualities", next, "qualities")} />
    </>
  );
  if (split)
    return (
      <div className="voice-design-structured-grid is-split">
        <h4 className="voice-design-group-heading">声の特徴（だれの声か）</h4>
        {voiceFields}
        <NotesField field="notes" label="声の特徴の追加要望" placeholder="例: 少しかすれた声、鼻にかかった甘い声、よく通る澄んだ声" value={value.notes} suggested={suggested.has("notes")} error={notesError} onChange={(next) => set("notes", next, "notes")} />
        <h4 className="voice-design-group-heading">話しぶり（どう話すか）</h4>
        {styleSelect("is-full-row")}
        {styleNotesField}
      </div>
    );
  return (
    <div className="voice-design-structured-grid">
      {voiceFields}
      {styleSelect()}
      <NotesField field="notes" label="追加要望・備考" placeholder="選択肢にない特徴や補足" value={value.notes} suggested={suggested.has("notes")} error={notesError} onChange={(next) => set("notes", next, "notes")} />
      {(styleNotes || styleNotesShown) && styleNotesField}
    </div>
  );
}

export type VoiceDesignSuggestedField = Field;

export function VoiceDesignTip({ label, paragraphs }: { label: string; paragraphs: string[] }) {
  return <InformationTip ariaLabel={`${label}のヒント`} paragraphs={paragraphs} />;
}
