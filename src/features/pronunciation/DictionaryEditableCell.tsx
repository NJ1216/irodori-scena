/* eslint-disable react-hooks/set-state-in-effect -- This component synchronizes controlled drafts and replays a commit held during 読みを推測 at explicit boundaries. */
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { PinIcon } from "../shared/PinIcon";
import { AiReceivingField } from "../shared/AiActivity";

type CellProps = {
  value: string;
  label: string;
  suggested?: boolean;
  locked?: boolean;
  /** 読みを推測 is running and may fill this blank, unpinned cell: it is shown as receiving and cannot be edited. */
  receiving?: boolean;
  /** The last 読みを推測 run just filled this cell. */
  landed?: boolean;
  onSave: (value: string) => Promise<void>;
  onLockChange: (locked: boolean) => Promise<void>;
};

export function DictionaryEditableCell({ value, label, suggested = false, locked = false, receiving = false, landed = false, onSave, onLockChange }: CellProps) {
  const [editing, setEditing] = useState(false),
    [draft, setDraft] = useState(value),
    [saving, setSaving] = useState(false),
    [locking, setLocking] = useState(false),
    [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const skipBlurSave = useRef(false);
  const shownValue = useRef(value);
  // A 読みを推測 run may fill this blank, unpinned cell; an editor already open here is read-only until it ends.
  const busy = receiving && !value && !locked;
  // Enter or leaving the editor during the run is replayed once it ends: an untouched editor closes on the landed
  // reading, a changed one saves what the user typed.
  const commitAfterRun = useRef(false);
  const [replayCommit, setReplayCommit] = useState(0);
  useEffect(() => {
    // An untouched open editor follows a value that arrived meanwhile, so leaving it does not save the old blank.
    const previous = shownValue.current;
    setDraft((current) => (!editing || current === previous ? value : current));
    shownValue.current = value;
  }, [editing, value]);
  useEffect(() => {
    if (editing) input.current?.focus();
  }, [editing]);
  const cancel = () => {
    skipBlurSave.current = true;
    setDraft(value);
    setError("");
    setEditing(false);
  };
  const save = async () => {
    if (skipBlurSave.current) {
      skipBlurSave.current = false;
      return;
    }
    if (busy && editing) commitAfterRun.current = true;
    if (saving || !editing || busy) return;
    if (draft === value) {
      setEditing(false);
      return;
    }
    setSaving(true);
    setError("");
    try {
      await onSave(draft);
      setEditing(false);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setSaving(false);
    }
  };
  useEffect(() => {
    if (busy || !commitAfterRun.current) return;
    commitAfterRun.current = false;
    setReplayCommit((count) => count + 1);
  }, [busy]);
  const replay = useEffectEvent(() => void save());
  useEffect(() => {
    if (replayCommit) replay();
  }, [replayCommit]);
  const toggleLock = async () => {
    if (locking) return;
    setLocking(true);
    setError("");
    try {
      await onLockChange(!locked);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setLocking(false);
    }
  };
  if (!editing) return <ReadingView value={value} label={label} suggested={suggested} locked={locked} busy={busy} landed={landed} locking={locking} error={error} onEdit={() => setEditing(true)} onToggleLock={() => void toggleLock()} />;
  return (
    <div className="dictionary-cell-editor">
      <input
        ref={input}
        value={draft}
        aria-label={label}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") void save();
          if (event.key === "Escape") cancel();
        }}
        onBlur={() => void save()}
        disabled={saving}
        readOnly={busy}
        aria-busy={busy || undefined}
      />
      {saving && <span className="dictionary-saving">保存中…</span>}
      {error && <small role="alert">{error}</small>}
    </div>
  );
}

function ReadingView({ value, label, suggested, locked, busy, landed, locking, error, onEdit, onToggleLock }: { value: string; label: string; suggested: boolean; locked: boolean; busy: boolean; landed: boolean; locking: boolean; error: string; onEdit: () => void; onToggleLock: () => void }) {
  return (
    <div className="dictionary-reading-cell">
      <AiReceivingField busy={busy} landed={landed}>
        <button className={`dictionary-cell-button${suggested ? " is-llm-suggested" : ""}`} onClick={() => !busy && onEdit()} aria-label={`${label}を編集`} aria-disabled={busy || undefined}>
          {value || <em>未設定</em>}
        </button>
      </AiReceivingField>
      {!value && (
        <button className={`dictionary-lock${locked ? " is-locked" : ""}`} onClick={onToggleLock} aria-label={`${label}を${locked ? "固定解除" : "固定"}`} aria-pressed={locked} disabled={locking || busy}>
          <PinIcon />
        </button>
      )}
      {error && <small role="alert">{error}</small>}
    </div>
  );
}
