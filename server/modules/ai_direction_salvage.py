"""Record extraction for a tags AI-direction response (JSON mode).

Every complete record is kept as usual. The one record that was cut off (or never closed) keeps the fields whose
string values were completed before the break, but only when its "line" is complete and one of the requested
aliases; a field whose value was cut is never kept. A value that carries a pipe record ("L181|base=...") is the
model writing the wrong protocol inside a value: it is dropped together with the fields written after it, because
those no longer belong to the line with any certainty. A "line" that is itself a pipe record ("L1|tags=...") names
its own line at its head, so it is no pollution: it is kept whole and the contract reads its owner and packed fields. The scanning itself is partial_json's.
"""
from __future__ import annotations

import json
from typing import Any, Callable

from server.modules.llm_contracts import extract_complete_records, records_array_start
from server.modules.partial_json import JsonScanner

_FIELD_NAMES = frozenset({"line", "tags", "base", "rate", "gap", "direction", "cue"})


def _salvaged_record(content: str, aliases: frozenset[str]) -> dict[str, Any] | None:
    start = records_array_start(content)  # the body may follow prose that has braces of its own
    if start is None:
        return None
    scanner = JsonScanner(content, key_before_colon=True)
    scanner.index = start - 1
    records = scanner.value()
    tail = records.items[-1] if records.items else None
    if tail is None or tail.kind != "object" or tail.closed:
        return None
    pairs: list[tuple[str, str]] = []
    for key, child in tail.members:
        if not (child.closed and isinstance(child.value, str)):
            break  # a cut value, or one that is not a string: nothing after it is certain
        pairs.append((key, child.value))
    else:
        if pairs and pairs[-1][1] in _FIELD_NAMES and content.rstrip().endswith(json.dumps(pairs[-1][1])):
            pairs.pop()  # a key name read as the value of the last field: the real value never came
    fields: dict[str, Any] = {}
    for key, value in pairs:
        fields.setdefault(key, value)
    return fields if fields.get("line") in aliases else None


def _without_pipe_pollution(record: dict[str, Any], aliases: frozenset[str]) -> dict[str, Any]:
    kept: dict[str, Any] = {}
    for key, value in record.items():
        if key == "line" and isinstance(value, str) and value.split("|", 1)[0].strip() in aliases:
            kept[key] = value
            continue
        if isinstance(value, str) and ("|" in value or "\n" in value or "\r" in value):
            break
        kept[key] = value
    return kept


def direction_record_extractor(aliases: frozenset[str]) -> Callable[[str], tuple[list[dict[str, Any]], bool]]:
    def extract(content: str) -> tuple[list[dict[str, Any]], bool]:
        records, truncated = extract_complete_records(content)
        if truncated and (salvaged := _salvaged_record(content, aliases)) is not None:
            records.append(salvaged)
        return [_without_pipe_pollution(record, aliases) for record in records], truncated
    return extract
