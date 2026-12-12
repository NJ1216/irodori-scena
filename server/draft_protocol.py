from __future__ import annotations

import re
from typing import Any, Iterable

from server.modules.direction_fields import (
    parse_direction_values,
    recover_inline_emoji_anchor,
    recover_leaked_json_direction,
    split_direction_payload,
    drop_leaked_emoji_anchor,
)
from server.modules.dialogue_text_hygiene import (
    leading_name_label,
    lift_braced_directions,
    lift_leading_stage_direction,
    split_field_residue,
    strip_invisible_characters,
    strip_reasoning_wrappers,
    strip_speaker_label,
)
from server.modules.tag_record_text_tail import recover_glued_tag_record
from server.plan_protocol_variants import parse_plan_protocol  # noqa: F401  (re-exported for callers)

def _clean_lines(content: str) -> Iterable[str]:
    normalized = strip_invisible_characters(strip_reasoning_wrappers(content)).replace("\r\n", "\n")
    # Some local models serialize requested record separators as the two
    # literal characters ``\\n``. Recover only when the following text is an
    # unmistakable compact-protocol record, leaving ordinary dialogue intact.
    normalized = re.sub(
        r"\\n(?=\s*(?:(?:NORMAL|SIM:[^|]*)\s*\||[A-Z]{1,3}\s*(?:\||:|：)|::(?:LINE|END|PERFORMANCE|TRANSITION)))",
        "\n",
        normalized,
    )
    for source in normalized.split("\n"):
        value = source.strip()
        if not value or value.startswith("```"):
            continue
        yield value


def _split_glued_rows(value: str, speakers: Iterable[str]) -> list[str]:
    """A row whose text runs straight into the next speaker's row ("B|…かのように……。A|……これは……。||tags=…",
    Gemma 4 26B, ai_job_902a6e7c4086 dialogue-14) is two rows. Only a known one-to-three letter cast alias right after
    sentence-final punctuation, before the row's fields, starts a new row; the spoken text is not changed. The fields
    start where split_direction_payload says (a "||", or one bar before a known field name)."""
    aliases = sorted((item for item in speakers if re.fullmatch(r"[A-Z]{1,3}", item)), key=len, reverse=True)
    if not aliases:
        return [value]
    names = "|".join(re.escape(item) for item in aliases)
    if not re.match(rf"(?:{names})\s*\|(?!\|)", value):
        return [value]
    start = value.index("|") + 1
    spoken = min((split_direction_payload(value[start:], tags=tags)[0] for tags in (False, True)), key=len)
    head, tail = value[:start + len(spoken)], value[start + len(spoken):]
    parts = re.split(rf"(?<=[。！？!?…」』）)])(?=(?:{names})\|(?!\|))", head)
    return [*parts[:-1], parts[-1] + tail]


def _split_escaped_name_rows(content: str, speaker_names: dict[str, Iterable[str]] | None) -> str:
    """A written "\\n" before a known cast name and a bar ("…。\\n悠希|続き") starts a row, as one before a cast alias
    does in _clean_lines, so joining the text's line breaks (join_text_breaks) never glues that row into the text."""
    names = sorted({str(name).strip() for values in (speaker_names or {}).values() for name in values
                    if str(name).strip()}, key=len, reverse=True)
    if not names:
        return content
    pattern = "|".join(re.escape(name) for name in names)
    return re.sub(rf"\\+n(?=\s*(?:{pattern})\s*[|｜](?![|｜]))", "\n", content)


def _field(value: str) -> tuple[str, str] | None:
    matched = re.match(r"^([A-Z_]+)\s*(?:\||:|：)\s*(.*)$", value)
    if not matched:
        return None
    return matched.group(1).upper(), matched.group(2).strip()


def parse_context_selection(
    content: str, *, allowed_cast_ids: set[str], allowed_fields: set[str]
) -> dict[str, set[str]]:
    """Parse optional-field requests keyed by a short, request-local cast alias.

    ``allowed_cast_ids`` keeps its historical name for callers, but values can
    now be aliases such as ``A``.  The legacy ``NEED|cast|field`` form remains
    readable while the preferred form is the smaller ``A|field``.
    """
    selected: dict[str, set[str]] = {cast_id: set() for cast_id in allowed_cast_ids}
    for value in _clean_lines(content):
        matched = re.match(r"^NEED\s*(?:\||:)\s*([^|:\s]+)\s*(?:\||:)\s*([A-Za-z][A-Za-z0-9_]*)$", value)
        if not matched:
            matched = re.match(r"^([^|:\s]+)\s*(?:\||:|：)\s*([A-Za-z][A-Za-z0-9_]*)$", value)
        if not matched:
            continue
        cast_id, field = matched.groups()
        if cast_id in allowed_cast_ids and field in allowed_fields:
            selected[cast_id].add(field)
    return selected


_END_MARK = re.compile(r"\|?\s*::END\s*$")


class _DialogueParser:
    """Line-by-line state of ``parse_dialogue_protocol``: finished lines, the open ``::LINE`` record and the counter."""

    def __init__(
        self, allowed_speakers: set[str] | None, speaker_aliases: dict[str, str] | None, expression_control: str,
        speaker_names: dict[str, Iterable[str]] | None = None,
    ) -> None:
        self.allowed_speakers = allowed_speakers
        self.speaker_aliases = speaker_aliases
        self.speaker_names = speaker_names or {}
        self.tags = expression_control == "tags"
        self.lines: list[dict[str, Any]] = []
        self.current: dict[str, Any] | None = None
        self.auto_number = 1
        # Most specific record shape first; the first handler that claims the line wins.
        self._handlers = (
            self._typed, self._scoped, self._developed, self._compact_sim, self._compact,
            self._compact_header, self._line_record, self._bare_header, self._end_marker, self._bracket,
            self._text_field,
        )

    def feed(self, value: str) -> None:
        for handler in self._handlers:
            if handler(value):
                return

    def finish(self) -> list[dict[str, Any]]:
        self._finish_current()
        return self.lines

    def _line_id(self) -> str:
        return f"L{self.auto_number:03d}"

    def _dialogue_payload(
        self, payload: str, *, recover_unseparated_emoji: bool = False,
    ) -> tuple[str, dict[str, str], bool]:
        text, direction_payload = split_direction_payload(payload, tags=self.tags)
        separator = direction_payload is not None
        values = parse_direction_values(direction_payload or "", tags=self.tags) if separator else {}
        text, values = recover_leaked_json_direction(text.strip(), values, tags=self.tags)
        if self.tags:  # a line-start record glued to the text when "||tags=" was dropped
            text, values = recover_glued_tag_record(text, direction_payload, values)
        if separator or recover_unseparated_emoji:
            if self.tags:
                text = drop_leaked_emoji_anchor(text)
            else:
                text, values = recover_inline_emoji_anchor(text, values)
        return text, values, bool(separator or values)

    def _spoken(self, speaker: str, text: str) -> str:
        """The text without the speaker's own label or a quote wrapped around the whole line."""
        labels = {speaker, *self.speaker_names.get(speaker, ())}
        for alias, canonical in (self.speaker_aliases or {}).items():
            if canonical == speaker:
                labels.add(alias)
                labels.update(self.speaker_names.get(alias, ()))
        return strip_speaker_label(text, labels)

    def _name_label(self, speaker: str, text: str) -> tuple[str, str | None]:
        """(text, conflicting speaker) after a leading "悠希|" name column. The label goes when it names the row's own
        speaker; when it names only another speaker the row's ownership is ambiguous, and that speaker is returned
        (the lowest alias when a name is shared) so the caller rejects the line instead of guessing."""
        owners, rest = leading_name_label(text, self.speaker_names)
        canonical = {self._canonical_speaker(owner) or owner for owner in owners}
        if owners and speaker not in canonical:
            return rest, sorted(canonical)[0]
        while owners and rest != text:  # the column twice, "悠希|悠希|…" (ai_job_f4ca3339a221 dialogue-03)
            text = rest
            owners, rest = leading_name_label(text, self.speaker_names)
            if speaker not in {self._canonical_speaker(owner) or owner for owner in owners}:
                break
        return text, None

    def _canonical_speaker(self, value: str) -> str | None:
        if self.speaker_aliases is not None:
            if value in self.speaker_aliases:
                return self.speaker_aliases[value]
            aliases = set(self.speaker_aliases.values())
            if len(aliases) == 1 and re.fullmatch(r"[A-Z]{1,3}", value):
                return next(iter(aliases))
        if self.allowed_speakers is None or value in self.allowed_speakers:
            return value
        return None

    def _finish_current(self) -> None:
        if self.current is not None and str(self.current.get("text", "")).strip():
            self.current["text"] = self._spoken(str(self.current["character_id"]), str(self.current["text"]))
            if not self.current.get("line_id"):
                self.current["line_id"] = self._line_id()
            self.lines.append({**self.current, "line_id": str(self.current["line_id"])})
            self.auto_number += 1
        self.current = None

    def _open_record(self, character_id: str, text: str, line_id: str | None = None) -> None:
        self.current = {"line_id": line_id or self._line_id(), "character_id": character_id, "text": text}

    def _add_dialogue(
        self, speaker: str, raw_payload: str, *, ids: dict[str, str] | None = None, mode: str | None = None,
        recover_unseparated_emoji: bool = False,
    ) -> None:
        """Close the open record and append one complete dialogue line; `ids` are the leading scene ids."""
        self._finish_current()
        def owns(alias: str) -> bool:
            return self._canonical_speaker(alias) == speaker
        payload = split_field_residue(_END_MARK.sub("", raw_payload).strip(), owns, tags=self.tags)
        text, values, attempted = self._dialogue_payload(payload, recover_unseparated_emoji=recover_unseparated_emoji)
        text, conflict = self._name_label(speaker, text)
        text, values = lift_braced_directions(self._spoken(speaker, text), values, owns)
        if attempted:
            text, values = lift_leading_stage_direction(text, values)
        if not text:
            return
        if mode is not None and re.fullmatch(r"SIM:[A-Za-z0-9_-]{1,24}", mode):
            values.setdefault("cue", mode)
        line = {"line_id": self._line_id(), **(ids or {}), "character_id": speaker, "text": text}
        if conflict:
            line["speaker_label_conflict"] = conflict
        if attempted:
            line["integrated_direction_attempted"] = True
        if values:
            line["integrated_direction"] = values
            line["integrated_direction_source_text"] = text
        self.lines.append(line)
        self.auto_number += 1

    def _typed(self, value: str) -> bool:
        typed = re.match(r"^(NORMAL|SIM:[^|]*)\s*\|\s*([^|\s]+)\s*\|\s*(.+)$", value)
        if not typed:
            return False
        mode, speaker_value, raw_payload = typed.groups()
        speaker = self._canonical_speaker(speaker_value)
        if speaker is None:
            return False
        self._add_dialogue(speaker, raw_payload, mode=mode, recover_unseparated_emoji=True)
        return True

    def _scoped(self, value: str) -> bool:
        scoped = re.match(
            r"^[Cc](\d+)\s*\|\s*([A-Za-z0-9_.-]{1,32})\s*\|\s*([A-Z]{1,3})\s*\|\s*(.+)$",
            value,
        )
        speaker = self._canonical_speaker(scoped.group(3)) if scoped else None
        if scoped is None or speaker is None:
            return False
        ids = {"development_id": scoped.group(2), "source_chapter_id": f"C{scoped.group(1)}"}
        self._add_dialogue(speaker, scoped.group(4), ids=ids)
        return True

    def _developed(self, value: str) -> bool:
        developed = re.match(r"^([A-Za-z0-9_.-]{1,32})\s*\|\s*([A-Z]{1,3})\s*\|\s*(.+)$", value)
        speaker = self._canonical_speaker(developed.group(2)) if developed else None
        if developed is None or speaker is None:
            return False
        self._add_dialogue(speaker, developed.group(3), ids={"development_id": developed.group(1)})
        return True

    def _compact_sim(self, value: str) -> bool:
        compact_sim = re.match(r"^([A-Z]{1,3})\s*\|\s*SIM:([^|]*)\|\s*(.+)$", value)
        speaker = self._canonical_speaker(compact_sim.group(1)) if compact_sim else None
        if compact_sim is None or speaker is None:
            return False
        self._finish_current()
        text = self._spoken(speaker, _END_MARK.sub("", compact_sim.group(3)).strip())
        if text:
            self.lines.append({"line_id": self._line_id(), "character_id": speaker, "text": text})
            marker = compact_sim.group(2).strip()
            if re.fullmatch(r"[A-Za-z0-9_-]{1,32}", marker):
                self.lines[-1]["simultaneous_marker"] = marker
            self.auto_number += 1
        return True

    def _compact(self, value: str) -> bool:
        compact = re.match(r"^([A-Z]{1,3})\s*(?:\||:|：)\s*(.+)$", value)
        if not compact and (self.allowed_speakers is not None or self.speaker_aliases is not None):
            compact = re.match(r"^([^|:：\s]+)\s*(?:\||:|：)\s*(.+)$", value)
        speaker = self._canonical_speaker(compact.group(1)) if compact else None
        if compact is None or speaker is None:
            return False
        self._add_dialogue(speaker, compact.group(2))
        return True

    def _compact_header(self, value: str) -> bool:
        compact_header = re.match(
            r"^::LINE[_\s-]?([A-Z]{1,3})(?:\s*(?:\||:|：)\s*|\s+)?(.*)$",
            value,
        )
        speaker = self._canonical_speaker(compact_header.group(1)) if compact_header else None
        if compact_header is None or speaker is None:
            return False
        self._finish_current()
        self._open_record(speaker, compact_header.group(2).strip())
        return True

    def _line_record(self, value: str) -> bool:
        record = re.match(r"^::LINE\s+([^\s]+)(?:\s+([^\s]+))?$", value)
        if not record:
            return False
        self._finish_current()
        first, second = record.groups()
        self._open_record(second or first, "", first if second else None)
        return True

    def _bare_header(self, value: str) -> bool:
        bare_header = re.match(r"^::(character_[A-Za-z0-9_-]+|[A-Z]{1,3})$", value)
        speaker = self._canonical_speaker(bare_header.group(1)) if bare_header else None
        if bare_header is None or speaker is None:
            return False
        self._finish_current()
        self._open_record(speaker, "")
        return True

    def _end_marker(self, value: str) -> bool:
        if value not in {"::END", "END_LINE"}:
            return False
        self._finish_current()
        return True

    def _bracket(self, value: str) -> bool:
        bracket = re.match(r"^[【\[]\s*([^】\]]{1,120}?)\s*[】\]]\s*(.+)$", value)
        if not bracket:
            return False
        self._finish_current()
        self._open_record(bracket.group(1).strip(), bracket.group(2).strip())
        return True

    def _text_field(self, value: str) -> bool:
        parsed = _field(value)
        if self.current is not None and parsed and parsed[0] in {"TEXT", "DIALOGUE"}:
            payload = parsed[1]
            inline_end = bool(_END_MARK.search(payload))
            self.current["text"] = _END_MARK.sub("", payload).strip()
            if inline_end:
                self._finish_current()
        return True


def parse_dialogue_protocol(
    content: str,
    *,
    allowed_speakers: set[str] | None = None,
    speaker_aliases: dict[str, str] | None = None,
    expression_control: str = "emoji",
    speaker_names: dict[str, Iterable[str]] | None = None,
) -> dict[str, Any]:
    """Parse the compact ``A|台詞`` protocol and salvage common variants.

    ``speaker_names`` (speaker or alias -> display names) lets a line shed its own leading "彩：" or 彩「…」 label.

    Long application IDs never need to be emitted by the model.  Legacy
    three-line records remain supported so existing debug fixtures and older
    providers do not become unreadable.
    """
    parser = _DialogueParser(allowed_speakers, speaker_aliases, expression_control, speaker_names)
    speakers = set(speaker_aliases or ()) | set(allowed_speakers or ())
    for value in _clean_lines(_split_escaped_name_rows(content, speaker_names)):
        for row in _split_glued_rows(value, speakers):
            parser.feed(row)
    lines = parser.finish()

    # Dialogue IDs are hints only. The application assigns immutable IDs after
    # validation, so repeated model IDs must not silently discard otherwise
    # salvageable text.
    for index, line in enumerate(lines):
        if line.get("integrated_direction_attempted") is True:
            line["integrated_direction_origin"] = f"R{index + 1}"
            line["integrated_direction_next_origin"] = f"R{index + 2}" if index + 1 < len(lines) else "END"
    return {"title": "Scene", "lines": lines}


def parse_performance_protocol(content: str) -> dict[str, Any]:
    performances: dict[str, dict[str, Any]] = {}
    transitions: dict[str, dict[str, Any]] = {}
    current_kind = ""
    current_key = ""
    current: dict[str, Any] | None = None

    def finish_current() -> None:
        nonlocal current_kind, current_key, current
        if current is None or not current_key:
            current_kind = ""
            current_key = ""
            current = None
            return
        if current_kind == "performance":
            performances[current_key] = current
        elif current_kind == "transition":
            transitions[current_key] = current
        current_kind = ""
        current_key = ""
        current = None

    for value in _clean_lines(content):
        # Preferred compact form.  The application already knows which line
        # follows L1/L2/etc., so the model only chooses the gap after this line.
        compact = re.match(
            r"^(L\d+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*(.*)$",
            value,
        )
        if compact:
            finish_current()
            line_id, speech_rate, gap_seconds, direction, performed_text = compact.groups()
            performances[line_id] = {
                "line_id": line_id,
                "performed_text": performed_text.strip(),
                "stage_direction": direction.strip(),
                "speech_rate": speech_rate.strip(),
            }
            transitions[f"{line_id}->NEXT"] = {
                "from_line_id": line_id,
                "to_line_id": "NEXT",
                "gap_seconds": gap_seconds.strip(),
                "intent": direction.strip(),
            }
            continue
        performance = re.match(r"^::PERFORMANCE\s+([^\s]+)$", value)
        if performance:
            finish_current()
            current_kind = "performance"
            current_key = performance.group(1)
            current = {"line_id": current_key}
            continue
        transition = re.match(r"^::TRANSITION\s+([^\s]+)\s+([^\s]+)$", value)
        if transition:
            finish_current()
            current_kind = "transition"
            current_key = f"{transition.group(1)}->{transition.group(2)}"
            current = {"from_line_id": transition.group(1), "to_line_id": transition.group(2)}
            continue
        if value in {"::END", "END_PERFORMANCE", "END_TRANSITION"}:
            finish_current()
            continue
        parsed = _field(value)
        if current is None or not parsed:
            continue
        key, payload = parsed
        if current_kind == "performance":
            if key in {"PERFORMED_TEXT", "TEXT"}:
                current["performed_text"] = payload
            elif key in {"DIRECTION", "STAGE_DIRECTION"}:
                current["stage_direction"] = payload
            elif key == "SPEECH_RATE":
                current["speech_rate"] = payload
        elif current_kind == "transition":
            if key == "GAP_SECONDS":
                current["gap_seconds"] = payload
            elif key in {"INTENT", "DIRECTION"}:
                current["intent"] = payload
    finish_current()
    return {"performances": performances, "transitions": transitions}
