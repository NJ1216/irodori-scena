import { useRef, useState } from "react";

type Props = {
  value: string;
  onChange: (value: string) => void;
  ariaLabel: string;
  placeholder?: string;
};

/** Text is reported on commit boundaries only: never while an IME composition is open. */
export function SearchField({ value, onChange, ariaLabel, placeholder }: Props) {
  const composing = useRef(false);
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <input
      type="search"
      className="search-field"
      aria-label={ariaLabel}
      placeholder={placeholder}
      value={draft ?? value}
      onCompositionStart={() => {
        composing.current = true;
      }}
      onChange={(event) => {
        if (composing.current) {
          setDraft(event.target.value);
          return;
        }
        setDraft(null);
        onChange(event.target.value);
      }}
      onCompositionEnd={(event) => {
        composing.current = false;
        setDraft(null);
        onChange(event.currentTarget.value);
      }}
    />
  );
}
