"""Dialogue records of a stream the app stopped (a loop) or lost (an interruption), and two recorded slips.

Recorded in ai_job_9eada5497b15 (gemma4:12b-mlx, Ollama, JSON schema, 2026-12-11): a record first appears with only
its speaker and text, and its tags, rate, gap and direction close later. The stop path used the records as they were
first published, so 27 lines lost the fields the model had written. The received text is read again instead, as at a
normal end. The same response ended some directions with `},{` (the model began the next line inside the string) and
wrote a `"cue":"SIM:S1"` member after it; the cue belongs to the broken line, not to the speaker's line.
"""
from __future__ import annotations

import re
from typing import Any

from server.registry import deps

EXCHANGE_PERIOD_MAX = 6  # the longest exchange the loop detector reads (draft_dialogue_loop_reason)
_OBJECT_BREAK = re.compile(r"\s*\}\s*,\s*\{\s*$")
_OWNER_KEYS = frozenset({"source", "source_complete"})


def without_object_break(record: dict[str, Any]) -> dict[str, Any]:
    """A field ending with `},{` keeps its text before the artefact; every member written after it (such as a cue)
    was written inside the broken line and is dropped. A field left empty is dropped. Nothing is added."""
    cleaned: dict[str, Any] = {}
    for key, value in record.items():
        if key in _OWNER_KEYS or not isinstance(value, str) or not _OBJECT_BREAK.search(value):
            cleaned[key] = value
            continue
        if kept := _OBJECT_BREAK.sub("", value):
            cleaned[key] = kept
        return {**cleaned, **{owner: record[owner] for owner in _OWNER_KEYS if owner in record}}
    return cleaned


def _periodic_start(keys: list[tuple[Any, ...]], period: int) -> int:
    """Where the run that repeats with this period and ends the list starts."""
    index = len(keys) - period - 1
    while index >= 0 and keys[index] == keys[index + period]:
        index -= 1
    return index + 1


def cut_repeated_exchange(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """After a loop stop: an exchange of 1-6 lines (same development, speaker and text) that repeats at the end keeps
    its first round, and the repetitions after it are cut. Lines before the loop stay as written."""
    keys = [(row.get("source"), row.get("speaker"), row.get("text")) for row in records]
    cut = len(records)
    for period in range(1, EXCHANGE_PERIOD_MAX + 1):
        start = _periodic_start(keys, period)
        if len(keys) - start >= 2 * period:
            cut = min(cut, start + period)
    return records[:cut]


def stopped_stream_records(
    contract: Any, *, received: str, published: list[dict[str, Any]], content: str, looped: bool,
) -> list[dict[str, Any]]:
    """The records of a stopped or lost stream. A record stream's received text is read again with the normal end's
    parser (fields that closed are kept; an unfinished field or line is not), because the published records hold
    each line as it first appeared. Without received text the published records are used, and a text stream is read
    by the contract's legacy parser. A loop stop also cuts the repeated exchange."""
    if published and received:
        records, _manifest, _partial = deps.contract_records(received, contract)
    else:
        records = list(published) or contract.legacy_parser(content)
    return cut_repeated_exchange(records) if looped else records
