"""Text-mode relation rows as the canonical `RELATION|target|field|...` parts, whatever separators a model used.

The template row (`RELATION|T1|関係性|…`) passes unchanged. Recorded gemma4:31b rows (2026-12-11) wrote one line
per target with colons and English field words: `RELATION:character_…:address(R1C1,h0):relationship(…)` and
`RELATION:character_…:address:R1C1:h0:name:relationship:…`. Those are split into one row per field; whether an
address resolves to an advertised candidate and honorific is still decided by the resolver.
"""
from __future__ import annotations

import re

_FIELDS = {
    "関係性": "関係性", "関係": "関係性", "relationship": "関係性",
    "呼び方候補": "呼び方候補", "address": "呼び方候補", "呼び方": "呼び方", "呼称": "呼び方",
    "設定呼称": "設定呼称", "custom": "設定呼称",
}
_TEMPLATE_FIELDS = {"関係性", "呼び方候補", "設定呼称", "呼び方"}
_WORDS = "|".join(sorted(map(re.escape, _FIELDS), key=len, reverse=True))
_FIELD = re.compile(r"(?:^|[|:：])\s*(" + _WORDS + r")\s*(?=[|:：(（]|$)", re.IGNORECASE)
_HEAD = re.compile(r"^RELATION\s*[|:：]\s*([^|:：(（\s]+)\s*(.*)$", re.IGNORECASE)


def _value(raw: str) -> str:
    raw = re.sub(r"^[|:：]\s*", "", raw.strip()).strip()
    if raw[:1] in "(（" and raw[-1:] in ")）":
        raw = raw[1:-1]
    return raw.strip().rstrip("|:：").strip()


def relation_rows(line: str) -> list[list[str]]:
    parts = [part.strip() for part in line.strip().split("|")]
    while len(parts) > 1 and parts[0] == parts[1] == "RELATION":
        parts.pop(0)
    if len(parts) >= 4 and parts[0] == "RELATION" and parts[2] in _TEMPLATE_FIELDS:
        return [parts]
    head = _HEAD.match("|".join(parts))
    if not head:
        return []
    target, rest = head[1], head[2]
    fields = list(_FIELD.finditer(rest))
    rows = []
    for index, field in enumerate(fields):
        end = fields[index + 1].start() if index + 1 < len(fields) else len(rest)
        value = _value(rest[field.end():end])
        name = _FIELDS.get(field[1]) or _FIELDS[field[1].lower()]
        if name == "関係性":
            rows.append(["RELATION", target, name, value])
        else:
            rows.append(["RELATION", target, name, *[token for token in re.split(r"[|:：,、\s]+", value) if token]])
    return rows
