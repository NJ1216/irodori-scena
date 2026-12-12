"""The three v5 tag kinds an AI job can use, and what each one covers.

表情 (expression): delivery tags, free tags and the base delivery. 音 (sound): sound/event tags. 範囲 (scope): scope markers.
A record, a piece of markup or a removal belongs to exactly one kind; a disabled kind is dropped on its own record.
"""
from __future__ import annotations

import re
from typing import Iterable

from server.modules.annotation_filter import FREE_TAG_MARKUP, SCOPE_MARKUP
from server.modules.llm_tag_policy import TagKind, TagRecord, TagReport, palette_kind

TAG_GROUPS = ("expression", "sound", "scope")
ALL_TAG_GROUPS = frozenset(TAG_GROUPS)
GROUP_LABELS = {"expression": "表情", "sound": "音", "scope": "範囲"}
_RECORD_GROUP: dict[TagKind, str] = {"delivery": "expression", "free": "expression", "event": "sound", "scope": "scope"}


def record_group(record: TagRecord) -> str:
    return _RECORD_GROUP[record.kind]


def group_labels(groups: Iterable[str]) -> str:
    """The kinds in display order, e.g. 表情・音."""
    present = set(groups)
    return "・".join(GROUP_LABELS[group] for group in TAG_GROUPS if group in present)


def keep_enabled_records(
    records: list[TagRecord], groups: frozenset[str], report: TagReport | None = None, blocked: frozenset[str] = frozenset(),
) -> list[TagRecord]:
    """The records of the enabled kinds; every other record is dropped on its own and reported as kind_disabled.

    A record of a `blocked` kind (enabled, but the line already has a tag of it) is reported as existing_kind.
    """
    kept: list[TagRecord] = []
    for record in records:
        if record_group(record) in groups:
            kept.append(record)
        elif report is not None:
            code = "existing_kind" if record_group(record) in blocked else "kind_disabled"
            report.dropped.append((f"{record.tag}@{record.target or record.placement}", code))
    return kept


def _free_markup_group(match: re.Match[str]) -> str:
    return _RECORD_GROUP[palette_kind(match.group(0)[1:-1]) or "free"]


def markup_groups(text: str) -> set[str]:
    """The kinds of the v5 markup already in the text."""
    groups = {_free_markup_group(match) for match in FREE_TAG_MARKUP.finditer(text)}
    if SCOPE_MARKUP.search(text):
        groups.add("scope")
    return groups


def strip_markup_groups(text: str, groups: Iterable[str]) -> str:
    """Remove the markup of the given kinds only; scope markers go and the enclosed words stay."""
    chosen = set(groups)
    text = FREE_TAG_MARKUP.sub(lambda match: "" if _free_markup_group(match) in chosen else match.group(0), text)
    return SCOPE_MARKUP.sub("", text) if "scope" in chosen else text
