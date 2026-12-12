"""Tags-job handling of the AI-draft dialogue lines: body cleaning and cut-off detection."""
from __future__ import annotations

import re
from typing import Any

from server.modules.ai_direction_rows import cut_item_key
from server.modules.expression_vocabulary import SCOPE_TAGS
from server.modules.llm_emoji_policy import is_emoji_component
from server.modules.llm_expression_mode import tag_enabled_for_cast
from server.modules.llm_tag_policy import llm_prose, palette_kind
from server.registry import deps


def expression_enabled_by_alias(request: Any, cast_alias_by_id: dict[str, str]) -> dict[str, bool]:
    """The per-cast switch of the job's generation (tags or emoji), keyed by the short cast alias."""
    enabled = tag_enabled_for_cast if request.expression_control == "tags" else deps.emoji_enabled_for_cast
    return {alias: enabled(request, cast_id) for cast_id, alias in cast_alias_by_id.items()}


_MARK_TOKEN = re.compile(r"\[[^\]\n]*\]$|</?[A-Za-z]+>$")
_DANGLING_TAIL = re.compile(r"(?:\[[A-Za-z ,'\-]*|</?[A-Za-z]*)$")


def strip_inline_anchor(text: str) -> str:
    """Drop a leaked `mark@phrase` tail (emoji, [tag] or <scope> right before @): the mark and the phrase, not the body."""
    at = text.rfind("@")
    if at <= 0:
        return text
    before, stripped = text[:at].rstrip(), False
    while before:
        match = _MARK_TOKEN.search(before)
        if match:
            before = before[:match.start()].rstrip()
        elif is_emoji_component(before[-1]):
            before = before[:-1].rstrip()
        else:
            break
        stripped = True
    return before if stripped else text


_SPEC_ITEM = re.compile(r"^\s*(\[[^\]\n]*\]|<[^>\n]*>|[A-Za-z][A-Za-z0-9 ,'\-]*|[^\w\s@;\[<]+)\s*@(.*)$", re.S)
_OCCURRENCE = re.compile(r"#\d+\s*$")


def _tag_name(mark: str) -> str:
    """A tag as written before @ (bare, [tag] or <scope>), lower-cased with single spaces."""
    mark = mark.strip()
    if mark[:1] in "[<" and mark[-1:] in "]>":
        mark = mark[1:-1].strip().lstrip("/")
    return " ".join(mark.lower().split())


def record_tag_names(tags: object) -> frozenset[str]:
    """The tags a record's own tags= field names; a body tag equal to one of them is protocol text."""
    if not isinstance(tags, str):
        return frozenset()
    return frozenset(_tag_name(item.partition("@")[0]) for item in tags.split(";") if "@" in item)


def _spec_phrase(item: str, record_tags: frozenset[str]) -> str | None:
    """The phrase of one `TAG@phrase[#N][~reason]` item, else None.

    The tag must be a palette tag, a scope, an emoji run or a tag of the record's own tags= field, and the phrase
    must not start with an ASCII letter, digit or "." (an e-mail address or a handle is never a tag spec).
    """
    match = _SPEC_ITEM.match(item)
    if not match:
        return None
    mark, rest = match.group(1).strip(), match.group(2)
    position = rest.strip().partition("~")[0].strip() in ("line_start", "line_end")
    if not position and rest[:1].isascii() and (rest[:1].isalnum() or rest[:1] == "."):
        return None
    name = _tag_name(mark)
    if mark[0] == "<":
        known = name in SCOPE_TAGS
    elif mark.isascii():
        known = palette_kind(name) is not None or name in record_tags
    else:
        known = all(is_emoji_component(character) for character in mark)
    if not known:
        return None
    phrase = _OCCURRENCE.sub("", rest.partition("~")[0]).strip()
    return "" if phrase in ("line_start", "line_end") else phrase


def strip_tag_spec_body(text: str, record_tags: frozenset[str] = frozenset()) -> str:
    """A body the model wrote as a tags spec (`delighted@おかえり。;shy@照れちゃう。`) keeps its phrases, in order.

    A body only partly written that way would show protocol text: it becomes empty, so that line alone is not taken.
    A body with no such item (an e-mail address, a handle, `OK@了解`) stays as written.
    """
    if "@" not in text:
        return text
    phrases = [_spec_phrase(item, record_tags) for item in text.split(";") if item.strip()]
    if all(phrase is None for phrase in phrases):
        return text
    if any(phrase is None for phrase in phrases):
        return ""
    return "".join(phrases)  # type: ignore[arg-type]


# A base value the model wrote right after the body with a comma instead of "||tags=…|base=" (Gemma 4 26B on llama.cpp:
# "…ませんよ。,gentle|rate=1.00"). Japanese text then an ASCII comma, then only English words up to the field part.
_COMMA_BASE_TAIL = re.compile(r"(?<=[^\x00-\x7f])\s*,\s*([A-Za-z][A-Za-z' -]*(?:,\s*[A-Za-z][A-Za-z' -]*)*?)\s*$")


def split_leaked_base_tail(text: str) -> tuple[str, str | None]:
    """(body, base) when the body ends in a leaked ",delivery[, word]" base value; else (text, None).

    At least one word must be a palette delivery tag ("wistful, relieved" is leaked; "thanks" stays spoken text). The
    whole value is handed on as the base proposal, whose own validation keeps or drops each part.
    """
    match = _COMMA_BASE_TAIL.search(text)
    if not match:
        return text, None
    parts = [" ".join(part.lower().split()) for part in match.group(1).split(",")]
    body = text[:match.start()].rstrip()
    if not body or not any(palette_kind(part) == "delivery" for part in parts):
        return text, None
    return body, ", ".join(parts)


def _without_leaked_base(line: dict[str, Any], text: str) -> str:
    """The body without a leaked base tail; the value becomes the line's base unless the record already has one."""
    text, base = split_leaked_base_tail(text)
    if base is not None:
        values = line.setdefault("integrated_direction", {})
        if isinstance(values, dict) and not values.get("base"):
            values["base"] = base
    return text


def clean_tag_lines(parsed: dict[str, Any]) -> None:
    """The LLM-authored body carries no markup or emoji; the recorded source text follows the cleaned body."""
    lines = []
    last = len(parsed.get("lines", [])) - 1
    for index, line in enumerate(parsed.get("lines", [])):
        values = line.get("integrated_direction")
        own_tags = record_tag_names(values.get("tags") if isinstance(values, dict) else None)
        text = llm_prose(strip_inline_anchor(strip_tag_spec_body(str(line.get("text", "")), own_tags)), "tags")
        if parsed.get("_partial") and index == last:
            text = _DANGLING_TAIL.sub("", text)  # a tag cut off at the end of a truncated body
        text = _without_leaked_base(line, text.strip()).strip()
        if not text:
            continue
        line["text"] = text
        if "integrated_direction_source_text" in line:
            line["integrated_direction_source_text"] = text
        lines.append(line)
    parsed["lines"] = lines


def finish_tag_lines(parsed: dict[str, Any], raw: str, expression_control: str) -> None:
    """Tags jobs only: the cut-off last row, then the cleaned body."""
    if expression_control != "tags":
        return
    if parsed.get("_partial") and parsed.get("_contract_mode") == "legacy":
        # Only a pipe response can end mid-item; a JSON record is complete or absent.
        mark_cut_last_line(parsed.get("lines", []), raw)
    clean_tag_lines(parsed)


def mark_cut_last_line(lines: list[dict[str, Any]], raw: str) -> None:
    """On a cut-off pipe response only the physically last row's last item can be incomplete.

    A cut tags item loses its last record (flag); any other cut item is dropped so the current value stays.
    """
    raw_lines = [row for row in raw.replace("\r", "").split("\n") if row.strip()]
    if not lines or not raw_lines or "||" not in raw_lines[-1] or raw_lines[-1].lstrip().startswith("::"):
        return
    values = lines[-1].get("integrated_direction")
    if not isinstance(values, dict):
        return
    _, key = cut_item_key(raw_lines[-1].partition("||")[2])
    if key == "tags":
        lines[-1]["integrated_tags_cut"] = True
    elif key:
        values.pop(key, None)
        if not values:
            del lines[-1]["integrated_direction"]
