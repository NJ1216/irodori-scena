"""The one-line outline protocol of the non-structured plan call and the layouts local models invent for it.

The app shows the line template (`PLAN_LINE_TEMPLATE`); a model may still write its own headings, so unambiguous
variants are normalized to the template's `KEY|value` lines before parsing. Creative text is never rewritten.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from server.modules.dialogue_text_hygiene import strip_invisible_characters, strip_reasoning_wrappers

# Shown to the model by the plan contract's legacy suffix; the labels are fixed, the model writes only the values.
PLAN_LINE_TEMPLATE = (
    "次の行形式だけを返す。行頭の英語の見出しと縦棒はそのまま書き、各値は一行に収める。JSON、Markdown、説明は書かない。\n"
    "TITLE|台本タイトル\n"
    "STORY|全体を貫く事実・目的・結末\n"
    "ENDING|作者が明示した終了条件の原文（明示がある場合だけ）\n"
    "CHAPTER|章番号|章タイトル\n"
    "OBJECTIVE|章の目的\n"
    "OPENING|章の開始状態\n"
    "SCENE|場面の目的と具体的な出来事|場面の開始状態|場面の終了状態（場面ごとに一行）\n"
    "CLOSING|章の終了状態\n"
    "NOVELTY|章で初めて起こること\n"
    "CONTINUITY|次へ引き継ぐ条件\n"
    "CAST_CONTEXT|cast記号|この台本での役割|読者向けの人物紹介（全章の後に、キャストごとに一行）"
)

# Tags jobs: each scene row ends with its weight (docs/notes/ai-draft-pipeline.md); v4.1 keeps the template above.
PLAN_LINE_TEMPLATE_WEIGHTED = PLAN_LINE_TEMPLATE.replace(
    "SCENE|場面の目的と具体的な出来事|場面の開始状態|場面の終了状態（場面ごとに一行）",
    "SCENE|場面の目的と具体的な出来事|場面の開始状態|場面の終了状態|場面の重み（light・normal・climax のどれか）"
    "（場面ごとに一行）")

# Japanese headings a model writes instead of the template's labels.
_HEADINGS = {
    "目的": "OBJECTIVE", "開始状態": "OPENING", "展開": "BEAT", "具体的展開": "BEAT", "出来事": "BEAT",
    "終了状態": "CLOSING", "新規性": "NOVELTY", "継続条件": "CONTINUITY", "タイトル": "TITLE", "あらすじ": "STORY",
}
_LABELS = {
    "TITLE", "STORY", "STORY_BIBLE", "OBJECTIVE", "OPENING", "BEAT", "BEATS", "CLOSING", "NOVELTY", "CONTINUITY",
    "RULE", "EXPANSION", "SUPPLEMENT", "SCENE", "ENDING", "SPEAKING_CAST", "CAST", "MENTIONED_CAST",
    "REFERENCE_CAST", "REQUIRED_PROFILE", "CONTEXT",
}
_END_MARKERS = {"END_CHAPTER", "::END_CHAPTER", "::END"}
_LIST_LABELS = {"BEAT", "CONTINUITY"}  # each following unlabelled line is one more item
_HEADING = re.compile(r"^[#*\s]*(" + "|".join(sorted(_HEADINGS, key=len, reverse=True)) + r")[*\s]*(?:[:：]\s*(.*))?$")
_ENGLISH = re.compile(r"^(?:::)?([A-Z_]+)\s*(?:[|:：]\s*(.*))?$")
_RECORD_START = re.compile(r"^(?:::)?(?:CHAPTER|CAST_CONTEXT)\s*[|:：]\s*\S")
_WIDE_BAR = re.compile(r"\s*｜(?![㐀-鿿々〆ヶ]+《)\s*")
_BULLET = re.compile(r"^(?:[-*・•]\s*|\d+[.)）]\s*)")


def plan_lines(content: str) -> Iterator[str]:
    for source in strip_invisible_characters(strip_reasoning_wrappers(content)).replace("\r\n", "\n").split("\n"):
        value = source.strip()
        if value and not value.startswith("```"):
            yield value


def _label(value: str) -> tuple[str, str] | None:
    english = _ENGLISH.match(value)
    if english and english[1] in _LABELS:
        return ("BEAT" if english[1] == "BEATS" else english[1]), (english[2] or "").strip()
    heading = _HEADING.match(value)
    return (_HEADINGS[heading[1]], (heading[2] or "").strip()) if heading else None


def _cast_row(value: str) -> str | None:
    """`A: 紹介`, `A: 名前：紹介` and `A|役割|紹介` inside a cast block; the middle part is read as the role."""
    row = re.fullmatch(r"([A-Z]{1,3})\s*[:：|]\s*(.+)", value)
    if not row:
        return None
    parts = re.split(r"\s*[:：|]\s*", row[2], maxsplit=1)
    # Only a short label before the separator is a role or name; a colon inside the introduction stays text.
    short = len(parts) == 2 and parts[1] and len(parts[0]) <= 20 and "。" not in parts[0]
    role, description = (parts if short else ["", row[2]])
    return f"CAST_CONTEXT|{row[1]}|{role}|{description}"


def normalize_plan_lines(lines: Iterable[str]) -> Iterator[str]:
    cast_block = False
    pending: tuple[str, list[str] | None] | None = None  # a label whose value continues on the following lines

    def flush() -> Iterator[str]:
        if pending and pending[1]:
            yield f"{pending[0]}|{''.join(pending[1])}"

    for value in lines:
        chapter = re.fullmatch(r"CHAPTER\s+(\d+)\s*[:：]?\s*(.*)", value)
        if chapter:
            yield from flush()
            cast_block, pending = False, None
            yield f"CHAPTER|{chapter[1]}|{chapter[2]}"
            continue
        if value in _END_MARKERS:
            yield from flush()
            cast_block, pending = False, None
            yield value
            continue
        if re.fullmatch(r"CAST_CONTEXT\s*[:：|]?\s*", value):
            yield from flush()
            cast_block, pending = True, None
            continue
        if _RECORD_START.match(value):
            # A chapter or cast row is a new record, never the continuation of an empty label above it ("ENDING|" left
            # empty swallowed every "CHAPTER|n|…" row: Gemma 4 26B, ai_job_455db9ae3fc6). Unlabelled "B|…" rows after
            # a cast row are the following casts.
            yield from flush()
            cast_block, pending = value.lstrip(":").startswith("CAST_CONTEXT"), None
            yield value
            continue
        if cast_block:
            if row := _cast_row(value):
                yield row
                continue
            cast_block = False
        labelled = _label(value)
        if labelled:
            yield from flush()
            key, payload = labelled
            if payload:
                yield f"{key}|{payload}"
            pending = (key, None) if key in _LIST_LABELS else (None if payload else (key, []))
            continue
        if pending:
            item = _BULLET.sub("", value).strip()
            if pending[1] is None:
                yield f"{pending[0]}|{item}"
            else:
                pending[1].append(item)
            continue
        yield value
    yield from flush()


def _new_chapter(title: str) -> dict[str, Any]:
    return {
        "title": title, "objective": "", "beats": [], "supplement_beats": [], "opening_state": "",
        "closing_state": "", "novelty_requirement": "", "continuity_requirements": [], "scenes": [],
        "speaking_casts": [], "mentioned_casts": [], "required_profile_fields": {},
    }


_TEXT_FIELDS = {"TITLE": "title", "OBJECTIVE": "objective", "OPENING": "opening_state", "CLOSING": "closing_state",
                "NOVELTY": "novelty_requirement"}
_LIST_FIELDS = {"BEAT": "beats", "EXPANSION": "beats", "SUPPLEMENT": "supplement_beats",
                "CONTINUITY": "continuity_requirements", "RULE": "continuity_requirements"}


def _add_alias(items: list[str], payload: str) -> None:
    alias = payload.split("|", 1)[0].strip()
    if alias and alias not in items:
        items.append(alias)


def _chapter_field(chapter: dict[str, Any], key: str, payload: str) -> None:
    if key in _TEXT_FIELDS:
        chapter[_TEXT_FIELDS[key]] = payload
    elif key in _LIST_FIELDS and payload:
        chapter[_LIST_FIELDS[key]].append(payload)
    elif key == "SCENE" and payload:
        # A full-width bar separates the parts only on a line without "|" ("SCENE|目的｜開始｜終了",
        # ai_job_abc3990d8fe6), and never as a ruby mark ("｜漢字《かんじ》"), which is text.
        parts = [part.strip() for part in re.split(r"\s*\|\s*" if "|" in payload else _WIDE_BAR, payload)]
        if parts[0]:
            chapter["scenes"].append({"purpose": parts[0], **({"start": parts[1]} if len(parts) > 1 and parts[1] else {}),
                                      **({"end": parts[2]} if len(parts) > 2 and parts[2] else {}),
                                      **({"weight": parts[3]} if len(parts) > 3 and parts[3] else {})})
    elif key in {"SPEAKING_CAST", "CAST"} and payload:
        _add_alias(chapter["speaking_casts"], payload)
    elif key in {"MENTIONED_CAST", "REFERENCE_CAST"} and payload:
        _add_alias(chapter["mentioned_casts"], payload)
    elif key in {"REQUIRED_PROFILE", "CONTEXT"} and payload:
        parts = [part.strip() for part in payload.split("|", 1)]
        if len(parts) == 2 and parts[0] and parts[1]:
            fields = chapter["required_profile_fields"].setdefault(parts[0], [])
            if parts[1] not in fields:
                fields.append(parts[1])


def _top_field(result: dict[str, Any], story: list[str], key: str, payload: str) -> None:
    if key == "TITLE" and not result["title"]:
        result["title"] = payload
    elif key in {"STORY", "STORY_BIBLE"} and payload:
        story.append(payload)


def _cast_context(result: dict[str, Any], value: str) -> bool:
    cast = re.match(r"^CAST_CONTEXT\s*[|:：]\s*([^|:：]+)\s*[|:：]\s*([^|:：]*)\s*[|:：]\s*(.+)$", value)
    # "CAST_CONTEXT|A|紹介" without the role part (ai_job_abc3990d8fe6): the one value is the introduction.
    short = None if cast else re.match(r"^CAST_CONTEXT\s*[|:：]\s*([A-Z]{1,3})\s*[|:：]\s*([^|｜]+)$", value)
    if not cast and not short:
        return False
    alias, role, description = (item.strip() for item in (cast.groups() if cast else (short[1], "", short[2])))
    if alias and description and alias not in result["cast_contexts"]:
        result["cast_contexts"][alias] = {"role": role, "description": description}
    return True


def parse_plan_protocol(content: str) -> dict[str, Any]:
    result: dict[str, Any] = {"title": "", "story_bible": "", "cast_contexts": {}, "chapters": []}
    current: dict[str, Any] | None = None
    story: list[str] = []
    for value in normalize_plan_lines(plan_lines(content)):
        if _cast_context(result, value):  # its own label and cast symbol: accepted before or after the chapters
            continue
        chapter = re.match(r"^(?:::)?CHAPTER\s*[|:：]\s*(?:(\d+)\s*[|:：]\s*)?(.*)$", value)
        if chapter or value in _END_MARKERS:
            if current is not None:
                result["chapters"].append(current)
            current = _new_chapter(chapter[2].strip()) if chapter else None
            continue
        field = re.match(r"^([A-Z_]+)\s*[|:：]\s*(.*)$", value)
        if not field:
            continue
        key, payload = field[1], field[2].strip()
        if key == "ENDING" and payload:
            result.setdefault("ending_quotes", []).append(payload)
        elif current is None:
            _top_field(result, story, key, payload)
        else:
            _chapter_field(current, key, payload)
    if current is not None:
        result["chapters"].append(current)
    result["story_bible"] = " ".join(story).strip()
    return result
