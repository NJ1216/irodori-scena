"""Per-record validation and insertion of the LLM's v5 tag proposals.

Records look like `TAG@TARGET[#N][~REASON]` separated by `;`. Each record is
accepted or dropped on its own; a dropped record never affects its siblings.
Text is only ever inserted into, never changed. No repair call is made.
Markup already in the source counts toward caps, duplicates and scope nesting.
A `;` cannot occur inside a phrase: it always separates records.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

import unicodedata

from server.modules.annotation_filter import FREE_TAG_MARKUP, SCOPE_MARKUP, strip_v5_markup
from server.modules.draft_validation import strip_draft_emojis
from server.modules.expression_vocabulary import EXCLUDED_WORDS, FREE_TAG_PATTERN, PALETTE_TAGS, SCOPE_TAGS, split_tag_parts
from server.modules.llm_emoji_policy import _normalize_anchor, is_emoji_component
from server.modules.tag_record_slips import repair_tag_items

TagKind = Literal["delivery", "event", "scope", "free"]
Placement = Literal["line_start", "before_phrase", "line_end"]
TAG_CAPS: dict[TagKind, int] = {"delivery": 2, "event": 2, "scope": 2, "free": 1}
_PACE_SCOPES = {"slow", "fast"}
_CHIP_LIKE = re.compile(r"\[[^\]\n]*\]")
_WORD = re.compile(r"[a-z]+")


@dataclass(frozen=True)
class TagRecord:
    kind: TagKind
    tag: str
    placement: Placement
    target: str
    occurrence: int
    reason: str


@dataclass
class TagReport:
    """Mutable collector owned by the caller; never stored in a project."""

    proposed: int = 0
    accepted: int = 0
    free_tags: list[tuple[str, str]] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)


def drop_tag(report: TagReport | None, raw: str, code: str) -> None:
    """Record a dropped proposal when the caller collects a report."""
    if report is not None:
        report.dropped.append((raw, code))


def _stem(word: str) -> str:
    """A simple English stem: up to two of s/es/ed/ing/er off the end, then a doubled final consonant."""
    for _ in range(2):
        for suffix in ("ing", "ed", "es", "er", "s"):
            if word.endswith(suffix) and len(word) - len(suffix) >= 3 and not (suffix == "s" and word.endswith("ss")):
                word = word[: -len(suffix)]
                break
        else:
            break
    if len(word) >= 4 and word[-1] == word[-2] and word[-1] not in "aeiou":
        word = word[:-1]
    return word


_EXCLUDED_STEMS = frozenset(_stem(word) for word in EXCLUDED_WORDS)


def palette_kind(tag: str) -> TagKind | None:
    """The kind of a palette tag; a comma tag whose parts are all delivery items or variants is a delivery tag."""
    if tag in PALETTE_TAGS:
        return "delivery" if PALETTE_TAGS[tag] == "delivery" else "event"
    parts = split_tag_parts(tag)
    return "delivery" if len(parts) > 1 and all(kind == "delivery" for _, kind in parts) else None


def _classify(raw_tag: str, reason: str) -> tuple[TagKind, str] | str:
    """Return (kind, normalised tag) or a drop code."""
    text = raw_tag.strip()
    scope = text.startswith("<") and text.endswith(">")
    if scope:
        text = text[1:-1]
    elif text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if not text.strip():
        return "malformed"
    if not text.isascii():
        return "non_ascii"
    tag = " ".join(text.lower().split())
    if scope:
        return ("scope", tag) if tag in SCOPE_TAGS else "unknown_scope"
    if not FREE_TAG_PATTERN.match(tag):
        return "pattern"
    known_kind = palette_kind(tag)
    if known_kind is not None:
        return (known_kind, tag)
    if _EXCLUDED_STEMS.intersection(_stem(word) for word in _WORD.findall(tag)):
        return "excluded_word"
    return ("free", tag) if reason else "free_no_reason"


def _parse_item(item: str) -> TagRecord | str:
    if any(is_emoji_component(character) for character in item):
        return "emoji"
    raw_tag, separator, rest = item.partition("@")
    if not separator or not raw_tag.strip():
        return "malformed"
    target, _, reason = rest.partition("~")
    target, reason = target.strip(), reason.strip()
    occurrence = 1
    if "#" in target:
        head, count = target.rsplit("#", 1)
        if count.isdigit():  # includes look-alike digits such as "²": those are malformed, not text
            if not (count.isascii() and len(count) <= 4 and int(count) > 0):
                return "malformed"
            target, occurrence = head.strip(), int(count)
    if not target:
        return "malformed"
    classified = _classify(raw_tag, reason)
    if isinstance(classified, str):
        return classified
    kind, tag = classified
    placement: Placement = target if target in ("line_start", "line_end") else "before_phrase"  # type: ignore[assignment]
    if (kind == "delivery" and placement == "line_end") or (kind == "scope" and placement != "before_phrase"):
        return "placement"
    return TagRecord(kind, tag, placement, "" if placement != "before_phrase" else target, occurrence, reason if kind == "free" else "")


def parse_tag_records(
    value: object, *, final_record_complete: bool = True, report: TagReport | None = None
) -> list[TagRecord]:
    if not isinstance(value, str) or value.strip().upper() in ("", "NONE"):
        return []
    items = [record for part in value.split(";") if part.strip() for record in repair_tag_items(part.strip(), palette_kind)]
    records: list[TagRecord] = []
    for index, item in enumerate(items):
        if report is not None:
            report.proposed += 1
        if index == len(items) - 1 and not final_record_complete:
            drop_tag(report, item, "truncated")
            continue
        parsed = _parse_item(item)
        if isinstance(parsed, str):
            drop_tag(report, item, parsed)
        else:
            records.append(parsed)
    return records


def _markup_spans(source: str) -> list[tuple[int, int]]:
    return [match.span() for pattern in (_CHIP_LIKE, SCOPE_MARKUP, FREE_TAG_MARKUP) for match in pattern.finditer(source)]


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and span_start < end for span_start, span_end in spans)


def _script(character: str) -> str | None:
    """The run a character belongs to for word boundaries: kanji, katakana or ASCII letters and digits."""
    if character.isascii():
        return "latin" if character.isalnum() else None
    if character == "々" or unicodedata.name(character, "").startswith("CJK UNIFIED"):
        return "kanji"
    return "katakana" if unicodedata.name(character, "").startswith("KATAKANA") else None


def _word_start(source: str, start: int, end: int) -> int:
    """An anchor that begins inside a katakana or Latin word moves to that word's start; in kanji only a one-kanji anchor
    inside a kanji run moves (夜[wistful]風 → [wistful]夜風), since a longer one (明日東京, 大学生活) is often a word of its own."""
    kind = _script(source[start]) if start < len(source) else None
    if kind == "kanji" and end - start != 1:
        return start
    while kind is not None and start > 0 and _script(source[start - 1]) == kind:
        start -= 1
    return start


def _resolve(source: str, record: TagRecord, spans: list[tuple[int, int]]) -> tuple[int, int] | None:
    if record.placement == "line_start":
        return 0, 0
    if record.placement == "line_end":
        return len(source), len(source)
    haystack, needle = _normalize_anchor(source), _normalize_anchor(record.target)
    found, search_from = 0, 0
    while True:
        start = haystack.find(needle, search_from)
        if start < 0:
            return None
        end = start + len(needle)
        if _overlaps(start, end, spans):
            search_from = start + 1
            continue
        found += 1
        if found == record.occurrence:
            return _word_start(source, start, end), end
        search_from = end


def _is_unspoken(character: str) -> bool:
    return character.isspace() or is_emoji_component(character) or unicodedata.category(character).startswith("P")


def _spoken_bounds(source: str, spans: list[tuple[int, int]]) -> tuple[int, int]:
    indexes = [
        index
        for index, character in enumerate(source)
        if not _is_unspoken(character) and not _overlaps(index, index + 1, spans)
    ]
    return (indexes[0], indexes[-1] + 1) if indexes else (0, 0)


def _conflict(tag: str, span: tuple[int, int], accepted: list[tuple[str, tuple[int, int]]]) -> str:
    for other_tag, (other_start, other_end) in accepted:
        start, end = span
        if (start < other_start < end < other_end) or (other_start < start < other_end < end):
            return "crossing"
        if other_tag == tag and (start <= other_start and other_end <= end or other_start <= start and end <= other_end):
            return "nesting"
    return ""


def _existing_scopes(source: str) -> list[tuple[str, tuple[int, int]]]:
    """Content ranges of scope pairs already in the source (unmatched markers are ignored)."""
    open_markers: list[tuple[str, int]] = []
    ranges: list[tuple[str, tuple[int, int]]] = []
    for match in SCOPE_MARKUP.finditer(source):
        name = match.group(0).strip("</>")
        if not match.group(0).startswith("</"):
            open_markers.append((name, match.end()))
            continue
        for index in range(len(open_markers) - 1, -1, -1):
            if open_markers[index][0] == name:
                ranges.append((name, (open_markers[index][1], match.start())))
                del open_markers[index:]
                break
    return ranges


def _seed_existing_tags(source: str, counts: dict[TagKind, int], seen: set[tuple[str, int, int]]) -> None:
    for match in FREE_TAG_MARKUP.finditer(source):
        tag = match.group(0)[1:-1]
        kind: TagKind = palette_kind(tag) or "free"
        counts[kind] += 1
        seen.update({(tag, match.start(), match.start()), (tag, match.end(), match.end())})


def apply_tag_records(source: str, records: list[TagRecord], *, report: TagReport | None = None) -> str | None:
    spans = _markup_spans(source)
    spoken = _spoken_bounds(source, spans)
    counts: dict[TagKind, int] = {"delivery": 0, "event": 0, "scope": 0, "free": 0}
    seen: set[tuple[str, int, int]] = set()
    accepted_scopes = _existing_scopes(source)
    _seed_existing_tags(source, counts, seen)
    accepted: list[tuple[TagRecord, tuple[int, int]]] = []
    for record in records:
        label = f"{record.tag}@{record.target or record.placement}"
        span = _resolve(source, record, spans)
        code = ""
        if span is None:
            code = "anchor_missing"
        elif record.kind == "scope" and record.tag in _PACE_SCOPES and span[0] <= spoken[0] and spoken[1] <= span[1]:
            code = "whole_line_pace"
        elif (record.tag, *span) in seen:
            code = "duplicate"
        elif counts[record.kind] >= TAG_CAPS[record.kind]:
            code = "cap"
        elif record.kind == "scope":
            code = _conflict(record.tag, span, accepted_scopes)
        if code or span is None:
            drop_tag(report, label, code)
            continue
        seen.add((record.tag, *span))
        counts[record.kind] += 1
        if record.kind == "scope":
            accepted_scopes.append((record.tag, span))
        if record.kind == "free" and report is not None:
            report.free_tags.append((record.tag, record.reason))
        accepted.append((record, span))
    if not accepted:
        return None
    if report is not None:
        report.accepted += len(accepted)
    return _insert(source, accepted)


def _insert(source: str, accepted: list[tuple[TagRecord, tuple[int, int]]]) -> str:
    # Per position: closing markers (innermost first), tags in record order, opening markers (outermost first).
    slots: dict[int, tuple[list, list, list]] = {}
    for order, (record, (start, end)) in enumerate(accepted):
        if record.kind == "scope":
            slots.setdefault(start, ([], [], []))[2].append((-end, order, f"<{record.tag}>"))
            slots.setdefault(end, ([], [], []))[0].append((-start, -order, f"</{record.tag}>"))
        else:
            slots.setdefault(start, ([], [], []))[1].append((order, 0, f"[{record.tag}]"))
    result = source
    for position in sorted(slots, reverse=True):
        closing, tags, opening = (sorted(group) for group in slots[position])
        result = result[:position] + "".join(item[2] for item in closing + tags + opening) + result[position:]
    return result


strip_tag_markup = strip_v5_markup  # removes free tags and scope markers; the enclosed words stay


def llm_prose(text: str, expression_control: str) -> str:
    """LLM-authored body or ト書き: it never carries markup; on tags models it carries no emoji either."""
    stripped = strip_v5_markup(text)
    return strip_draft_emojis(stripped) if expression_control == "tags" else stripped


_HTML_LIKE_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9:_-]*(?:\s[^<>\n]*)?/?>")


def direction_prose(text: str, expression_control: str) -> str:
    """LLM-authored ト書き: llm_prose without HTML/XML-like tags a model leaked (such as a stray `</div>`)."""
    return _HTML_LIKE_TAG.sub("", llm_prose(text, expression_control))
