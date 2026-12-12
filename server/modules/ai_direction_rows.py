"""Row-level reading of a pipe-format AI-direction response (tags jobs).

Rows are merged per field (a later row for the same line wins field by field).
When the response was cut off, only the physically last row can be incomplete,
and only its last item: a tags item loses its last record, any other item is
dropped so the current value stays. Field order does not matter.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from server.modules.direction_fields import DIRECTION_KEYS, TAGS_FIELD_SEPARATOR

_KEYS = DIRECTION_KEYS
_KEY_PREFIXES = sorted({key[:size] for key in _KEYS for size in range(1, len(key) + 1)}, key=len, reverse=True)
# A separator followed by (a start of) the next key name: the item before it is complete.
_CUT_AT_KEY = re.compile(r"(?:\|+|;)(?:" + "|".join(_KEY_PREFIXES) + r")?$")


@dataclass
class DirectionRows:
    values: dict[str, dict[str, str]] = field(default_factory=dict)
    tags_cut_alias: str = ""


def _items(text: str) -> list[tuple[str, str]]:
    items = []
    for part in TAGS_FIELD_SEPARATOR.split(text):
        key, separator, value = part.partition("=")
        if separator and key.strip() in _KEYS:
            items.append((key.strip(), value.strip().rstrip("|").rstrip()))
    return items


# A row head: the line alias, tolerated with a list bullet, bold/code marks and spaces, then a half- or full-width bar.
_ROW_HEAD = re.compile(r"^[\s>*_`\-•・]*(L\d+)[\s*_`]*[|｜](.*)$", re.IGNORECASE | re.DOTALL)


def _row(line: str) -> tuple[str, str] | None:
    matched = _ROW_HEAD.match(line.strip())
    if matched and matched.group(2).strip():
        return matched.group(1).upper(), matched.group(2).lstrip()
    return None


def cut_item_key(rest: str) -> tuple[str, str]:
    """For the physically last row of a cut-off response: (rest without a between-items tail, key of a possibly cut last item).

    The key is empty when the cut fell between items, so every item is complete.
    """
    if _CUT_AT_KEY.search(rest):
        return _CUT_AT_KEY.sub("", rest), ""
    items = _items(rest)
    return rest, items[-1][0] if items else ""


def parse_direction_rows(raw: str, *, partial: bool) -> DirectionRows:
    lines = [line for line in raw.replace("\r", "").split("\n") if line.strip()]
    result = DirectionRows()
    for index, line in enumerate(lines):
        row = _row(line)
        if row is None:
            continue
        alias, rest = row
        last_row = partial and index == len(lines) - 1
        cut_key = ""
        if last_row:
            rest, cut_key = cut_item_key(rest)
        items = _items(rest)
        if cut_key and items:
            if cut_key == "tags":
                result.tags_cut_alias = alias
            else:
                items = items[:-1]
        result.values.setdefault(alias, {}).update(items)
    return result
