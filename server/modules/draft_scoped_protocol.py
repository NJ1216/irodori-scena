"""Retain explicit source ownership and completion in non-schema responses."""
from __future__ import annotations

import re

from server.draft_protocol import parse_dialogue_protocol

_MARKER = re.compile(r"\s*::(SOURCE|SOURCE_END)\|([A-Za-z0-9_.-]{1,64})\s*")
# Variant spellings a local model wrote (Gemma 4 26B, 2026-12-11): "::D2.2|", "::D1.2_END|" and an empty "::SOURCE_END|".
# A bare marker needs a dotted development ID ("D1.2"), so a "::A" speaker header is never read as a source.
_BARE_MARKER = re.compile(r"\s*::([A-Za-z]\d+(?:\.\d+)+)(_END)?\|?\s*")
_EMPTY_END = re.compile(r"\s*::SOURCE_END\|?\s*")
# A marker written inside a dialogue row (Gemma 4 26B, ai_job_abc3990d8fe6, 2026-12-11):
# "::D8.2|B|台詞…||::SOURCE_END|". The row is split at the marker; the spoken text is not changed.
_INLINE_END = re.compile(r"(?<=\S)[ \t]*(?=::(?:SOURCE_END\b|SOURCE\||[A-Za-z]\d+(?:\.\d+)+_END\b))")
_LEADING_OPEN = re.compile(r"^([ \t]*::(?:SOURCE\|[A-Za-z0-9_.-]{1,64}|[A-Za-z]\d+(?:\.\d+)+))\|(?=[^\s|])", re.M)
# Any end-marker shape; only a call that owns one development reads it (a bare "::" is a cut-off line, not an end).
# A closing bar after the ID is part of the marker: "::D1.2_END|D1.2|" (ai_job_902a6e7c4086 dialogue-02).
_ANY_END = re.compile(
    r"\s*::\s*(?:SOURCE[_ -]?END|END[_ -]?SOURCE|END|[A-Za-z]\d+(?:\.\d+)*[_ -]?END)\s*(?:[|:：]\s*[A-Za-z0-9_.-]{0,64})?\|?\s*",
    re.IGNORECASE,
)


def split_inline_markers(content: str) -> str:
    """Put a source marker written before or after a dialogue row on its own row."""
    return _LEADING_OPEN.sub(r"\1\n", _INLINE_END.sub("\n", content))


def _marker(row: str, source: str | None) -> tuple[str, str | None] | None:
    """(kind, source ID) of a source marker row; an empty end marker closes the open source (None when none is open)."""
    if marker := _MARKER.fullmatch(row):
        return marker.group(1), marker.group(2)
    if marker := _BARE_MARKER.fullmatch(row):
        return ("SOURCE_END" if marker.group(2) else "SOURCE"), marker.group(1)
    if _EMPTY_END.fullmatch(row):
        return "SOURCE_END", source
    return None


def _named_section(content: str, owned: str) -> tuple[list[str], bool] | None:
    """Rows of the section whose opening marker names the owned development, or None when no marker names it.
    Other sections are not this call's; rows after the owned section's end stay its own until another opens."""
    rows: list[str] = []
    opened: str | None = None
    found = complete = False
    for row in content.splitlines():
        marker = _marker(row, opened)
        if marker and marker[0] == "SOURCE":
            opened = marker[1]
            found = found or _same(opened, owned)
            continue
        ending = (marker and marker[0] == "SOURCE_END") or _ANY_END.fullmatch(row)
        if ending:
            complete = complete or _same(opened, owned)
            opened = owned if _same(opened, owned) else None
            continue
        if _same(opened, owned):
            rows.append(row)
    return (rows, complete) if found else None


def _same(source: str | None, owned: str) -> bool:
    return source is not None and source.strip().upper() == owned.strip().upper()


def _owned_rows(content: str, owned: str) -> tuple[list[str], bool]:
    """A call that owns one development (owner decision 2026-12-11). A section whose marker names the owned ID is
    taken with its completion; only when no marker names it do the app, not the model's marker IDs, decide:
    rows before any marker and in the first opened section are the owned development's, any end marker completes
    it, and a different development opened after that is not taken (it was not requested)."""
    if "::LINE" not in content and (named := _named_section(content, owned)) is not None:
        return named
    rows: list[str] = []
    opened: str | None = None
    complete = False
    line_records = "::LINE" in content  # there "::END" closes one ::LINE record, not the development
    for row in content.splitlines():
        marker = _marker(row, opened)
        if marker and marker[0] == "SOURCE":
            if opened is None or marker[1] == opened:
                opened = marker[1]
                continue
            break  # a second, different development: not this call's
        if (marker and marker[0] == "SOURCE_END") or (_ANY_END.fullmatch(row) and not (
                line_records and row.strip().upper() == "::END")):
            complete = True
            continue
        rows.append(row)  # rows after an end marker stay this development's, as before
    return rows, complete


def parse_scoped_dialogue(content: str, *, owned_source: str | None = None, **options):
    """Lines with their development ID and completion. With `owned_source` (a non-structured call that owns exactly
    one development) every line is that development's and any end-marker shape completes it."""
    content = split_inline_markers(content)
    if owned_source is not None:
        rows, complete = _owned_rows(content, owned_source)
        lines = parse_dialogue_protocol("\n".join(rows), **options)["lines"]
        for line in lines:
            line["development_id"] = owned_source
            if complete:
                line["source_complete"] = True
        return {"lines": lines}
    lines, buffer = [], []
    source = None

    def flush(complete=False):
        parsed = parse_dialogue_protocol("\n".join(buffer), **options)["lines"]
        for line in parsed:
            if source:
                line["development_id"] = source
                if complete:
                    line["source_complete"] = True
        lines.extend(parsed)
        buffer.clear()

    for row in content.splitlines():
        marker = _marker(row, source)
        if marker:
            kind, identity = marker
            flush(kind == "SOURCE_END" and identity is not None and identity == source)
            source = identity if kind == "SOURCE" else None
        else:
            buffer.append(row)
    flush()
    return {"lines": lines}
