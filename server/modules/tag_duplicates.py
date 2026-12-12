"""Deterministic removal of meaningless repeated tags in accepted v5 line text (tags models only; emoji are never touched)."""
from __future__ import annotations

import re

from server.modules.base_delivery import base_delivery_tag

_TAG = r"\[[^\[\]\n]+\]"
_GAP = r"[ \t　]*"  # spaces and tabs (also full-width); a line break is text, not "nothing between"
# Two or more square-bracket tags with only whitespace between them.
_TAG_RUN = re.compile(rf"{_TAG}(?:{_GAP}{_TAG})+")
_TAG_OR_GAP = re.compile(rf"({_GAP})({_TAG})")
_LEADING_TAG = re.compile(rf"^\s*({_TAG})")


def _same_tag(tag: str) -> str:
    """The comparable form of one bracket tag: comma parts trimmed and joined the way the base delivery is, whitespace collapsed."""
    parts = [" ".join(part.split()) for part in tag[1:-1].split(",")]
    return ", ".join(part for part in parts if part)


def _collapse_run(match: re.Match[str]) -> str:
    kept: list[str] = []
    previous = ""
    for gap, tag in _TAG_OR_GAP.findall(match.group(0)):
        same = _same_tag(tag)
        if same == previous:
            continue
        kept.append((gap if kept else "") + tag)
        previous = same
    return "".join(kept)


def collapse_adjacent_repeats(text: str) -> str:
    """Keep one of an identical tag written again right after itself (nothing but whitespace between). Words between make two events."""
    return _TAG_RUN.sub(_collapse_run, text)


def drop_tag_equal_to_base(text: str, base_delivery: object) -> str:
    """Drop a delivery tag identical to the line's base delivery at the very start of the text (after leading whitespace); any other tag stays."""
    tag = base_delivery_tag(base_delivery)
    if tag is None:
        return text
    wanted = _same_tag(tag)
    result = text
    while (leading := _LEADING_TAG.match(result)) is not None and _same_tag(leading.group(1)) == wanted:
        result = result[leading.end():].lstrip()
    return result


def without_redundant_tags(text: str, base_delivery: object) -> str:
    return drop_tag_equal_to_base(collapse_adjacent_repeats(text), base_delivery)
