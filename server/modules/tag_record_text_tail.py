"""A tags record a model glued to its spoken text instead of writing it after "||tags=" (text dialogue protocol).

Recorded with Gemma 4 26B-A4B on llama.cpp (ai_job_455db9ae3fc6, ai_job_abc3990d8fe6, 2026-12-11): the field separator
was dropped and the line-start record followed the text, as in "…ね。,calm@line_start|rate=…", "…ね。@line_start|tags=…",
"…ね。@line_start|serious, determined" or "…ね。@line_start, excited". "@line_start" and "@line_end" never occur in speech,
so such a tail is protocol: its tags become the record's tags, a bare anchor is dropped and the text stays verbatim.
"""
from __future__ import annotations

import re

from server.modules.llm_tag_policy import palette_kind

_WORDS = r"[a-z][a-z' -]*(?:\s*,\s*[a-z][a-z' -]*)*"
_TAIL = re.compile(
    rf"\s*,?\s*(?P<before>{_WORDS})?\s*@\s*(?P<anchor>line_start|line_end)"
    rf"\s*(?:[,|]\s*(?P<after>{_WORDS}))?\s*$"
)
_FIELD_HEAD = re.compile(rf"\s*(?P<before>{_WORDS})\s*@\s*(?P<anchor>line_start|line_end)\s*(?:,\s*(?P<after>{_WORDS}))?\s*")


def _parts(words: str | None) -> list[str]:
    return [" ".join(part.split()) for part in (words or "").split(",") if part.strip()]


def _palette_suffix(parts: list[str]) -> int:
    """How many trailing parts are palette tags; a tag whose name has a comma ("serious, composed narrative tone")
    counts as its two parts. Parts before them are spoken text, so a word like "ok" written before a slip stays."""
    taken = len(parts)
    while taken:
        if taken >= 2 and palette_kind(f"{parts[taken - 2]}, {parts[taken - 1]}"):
            taken -= 2
        elif palette_kind(parts[taken - 1]):
            taken -= 1
        else:
            break
    return len(parts) - taken


def _record(tags: list[str], anchor: str) -> str | None:
    return f"{', '.join(tags)}@{anchor}" if tags else None


def split_glued_tag_record(text: str) -> tuple[str, str | None, bool]:
    """(text, tags record or None, whether a tail was removed). Only the tail from the anchor group on is removed;
    words before it that are not palette tags stay in the text."""
    match = _TAIL.search(text)
    if not match:
        return text, None, False
    before = _parts(match.group("before"))
    # ",curious@line_start" right after the text: the comma is the dropped separator, so the whole group is the record
    comma_led = "," in text[match.start():match.start("before")] if match.group("before") else False
    kept = 0 if comma_led else len(before) - _palette_suffix(before)
    body = text[:match.start()]
    if kept:  # spoken words before the palette tags stay as written, up to the comma before the first tag
        commas = [comma.start() for comma in re.finditer(",", match.group("before"))]
        cut = commas[kept - 1] if kept < len(before) else len(match.group("before"))
        body = text[:match.start("before")] + match.group("before")[:cut]
    body = body.rstrip()
    if not body:
        return text, None, False
    return body, _record(before[kept:] + _parts(match.group("after")), match.group("anchor")), True


def field_head_tag_record(direction_payload: str | None) -> str | None:
    """A tags record written as the first field without "tags=" ("||serious@line_start|rate=…")."""
    if not direction_payload:
        return None
    head = re.split(r"[|｜]", direction_payload, maxsplit=1)[0]
    match = _FIELD_HEAD.fullmatch(head)
    if not match:
        return None
    return _record(_parts(match.group("before")) + _parts(match.group("after")), match.group("anchor"))


def _direction_tag_record(direction: str | None) -> str | None:
    """A direction written only as palette tags ("serious, hesitant", "gentle, calm@line_end") is a tags record."""
    match = re.fullmatch(rf"\s*(?P<before>{_WORDS})\s*(?:@\s*(?P<anchor>line_start|line_end))?\s*", direction or "")
    if not match:
        return None
    parts = _parts(match.group("before"))
    if _palette_suffix(parts) != len(parts):
        return None
    return _record(parts, match.group("anchor")) if match.group("anchor") else ", ".join(parts)


def recover_glued_tag_record(
    text: str, direction_payload: str | None, values: dict[str, str],
) -> tuple[str, dict[str, str]]:
    """The text without a glued record; the record becomes the tags unless the line wrote its own tags= field.
    A direction holding only palette tags moves to the tags the same way (the record had no tags of its own)."""
    text, record, _ = split_glued_tag_record(text)
    record = record or field_head_tag_record(direction_payload)
    if not values.get("tags") and not record and (moved := _direction_tag_record(values.get("direction"))):
        values = {key: value for key, value in values.items() if key != "direction"}
        record = moved
    if record and not values.get("tags"):
        values = {**values, "tags": record}
    return text, values
