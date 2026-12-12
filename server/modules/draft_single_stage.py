"""Short drafts: the outline and the dialogue in one call instead of a planning call followed by dialogue packets.

A draft of at most SINGLE_STAGE_MAX_MINUTES whose target (and its whole output) fits one dialogue call gets a deterministic one-chapter plan
with the single development SINGLE_STAGE_SOURCE. Its first dialogue call also writes the script title, the cast
introductions and a short outline before the dialogue; each of them is accepted on its own (docs/notes/ai-draft-pipeline.md).
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

from server.registry import deps
from server.modules.anthropic_messages import is_anthropic_base_url
from server.modules import draft_schedule
from server.modules.draft_call_fit import output_reservation
from server.modules.llm_contracts import strict_object
from server.modules.partial_json import scan_json_object

# Raised from 2 to 5 minutes for the paid Anthropic experiment (owner-delegated 2026-12-11, docs/notes/ai-draft-pipeline.md).
SINGLE_STAGE_MAX_MINUTES = 5.0
# Safety room left under the provider output limit after the whole script and its header are reserved.
SINGLE_STAGE_OUTPUT_MARGIN = 1024
# Characters per line assumed when no line has been accepted yet (as in the dialogue instructions).
_ASSUMED_LINE_CHARACTERS = 45
# A single-stage call of two minutes or more plans its lines at this length instead (docs/notes/ai-draft-pipeline.md):
# Claude Sonnet 5.5 wrote as many lines as recommended in every recorded single-stage call (9/9, 18/17, 17/17, 35/34,
# 34/34), and from two minutes on its lines averaged 28.5-31.5 characters, so the 45-character count left the
# 5-minute drafts at 996 and 980 of 1,520 characters (ai_job_00e574bf2108, ai_job_d741e4a85df6). The one recorded
# 1-minute call wrote 47-character lines and keeps the 45-character count.
SINGLE_STAGE_LINE_CHARACTERS = 32
SINGLE_STAGE_SHORT_LINE_MINUTES = 2.0
# Developments one dialogue call may write on the measured route; every other route keeps three (structured) or one.
MEASURED_ROUTE_DIALOGUE_BATCH = 6
SINGLE_STAGE_SOURCE = "D1.1"
# The one call is never re-measured and followed, so it may write up to the band's upper bound (70 of the target's
# 60 s per minute) when its lines read fast; that much output is reserved (docs/notes/ai-draft-pipeline.md).
SINGLE_STAGE_MAXIMUM_RATIO = 70 / 60
_CHAPTER_TITLE = "本編"
_BEAT = ("テーマ全体を一つの場面として、導入から結末まで書き切る。outlineで決めた順に、短い導入、"
         "具体的な出来事・質問と答え・判断を持つ本編、短い締めを置く。")
_CLOSING = "作者条件とそれまでの進行を踏まえ、自然に締めくくる。"

SINGLE_STAGE_RULES = """
今回は短い台本なので、構成作家も兼ねて構成と台詞を一回で作る。先にtitle・casts・outlineで全体を決め、その流れに沿って台詞を最後まで書く。
outlineには実際に話す出来事・具体例・質問と答え・判断を書く。「近況を語る」「盛り上がる」のような枠だけにしない。作者が題材を指定していない箇所は、その舞台で自然な具体的内容を創作する。挨拶と締めは短くし、本編には別々の新しい情報を持つ山を置く。
current_packetのobjectiveに書かれた方針で、作者入力の情報量を尺に合わせる。作者が物語の終了条件を明示している場合は、最後にその状態を実際に成立させて締める。明示がなければ自然に締める。演出・文体・話し方の指示は終了条件ではない。
titleは台本の内容を端的に表す短い固有のタイトルにする。castsにはparticipating_casts全員について一人一件ずつ、castに短いcast記号、roleにこの台本での日本語の役割、descriptionにこの台本を読む人のための一〜二文の自然な人物紹介を書く。profileの項目名を転記した「名前：… 年齢：…」のような表や、演技指示・命令・制作メモは書かない。
"""
SINGLE_STAGE_SCHEMA_LEAD = (
    "出力はtitle、casts、outline、developmentsの順にキーを持つJSON objectだけとする。"
    "outlineは全体の流れを3〜5項目の短い文で示す配列とする。"
)
SINGLE_STAGE_LEGACY_HEAD = (
    "最初に `::TITLE|台本タイトル` を一行、続けてparticipating_casts全員について "
    "`::CAST|cast記号|役割|人物紹介` を一人一行、全体の流れを `::OUTLINE|一文` で3〜5行書いてから本文へ進む。\n"
)
_HEADER_LINE = re.compile(r"\s*::(TITLE|CAST|OUTLINE)\|(.*)")


# Header output reserved on top of the dialogue: the title, one introduction per cast and up to five outline items.
_HEADER_BASE_TOKENS, _HEADER_TOKENS_PER_CAST, _HEADER_OUTLINE_TOKENS = 160, 220, 5 * 90


def _measured_route(request: Any, structured: bool, provider_output_limit: Any) -> bool:
    """The route measured on 2026-12-11: a v5 (tags) job with structured streaming on the official Anthropic endpoint
    whose output limit is known. Other official endpoints, any other OpenAI-compatible server (remote or local),
    v4.1 emoji jobs and the one-line protocol keep the hierarchical pipeline until they are measured."""
    return (getattr(request, "expression_control", "emoji") == "tags" and structured
            and is_anthropic_base_url(str(request.base_url or ""))
            and isinstance(provider_output_limit, int) and provider_output_limit > 0)


def single_stage_line_characters(target_minutes: float) -> int:
    """The line length a single-stage call's recommended line count assumes (no line is accepted before it)."""
    return (SINGLE_STAGE_LINE_CHARACTERS if float(target_minutes) >= SINGLE_STAGE_SHORT_LINE_MINUTES
            else _ASSUMED_LINE_CHARACTERS)


def single_stage_output_tokens(target_characters: int, cast_count: int, target_minutes: float = 0) -> int:
    """Output the single call may need: the dialogue up to the band's upper bound plus the title, casts and outline."""
    reserved = math.ceil(max(0, target_characters) * SINGLE_STAGE_MAXIMUM_RATIO)
    return (output_reservation(reserved, single_stage_line_characters(target_minutes))
            + single_stage_header_tokens(cast_count))


def single_stage_eligible(request: Any, target_characters: int, max_block: int, *, structured: bool,
                          provider_output_limit: Any, cast_count: int = 1) -> bool:
    """A short draft on the measured route whose whole target fits one dialogue call and whose whole output fits the
    model's known output limit with a margin; anything else keeps the hierarchical pipeline."""
    return (_measured_route(request, structured, provider_output_limit)
            and float(request.target_minutes) <= SINGLE_STAGE_MAX_MINUTES and 0 < target_characters <= max_block
            and single_stage_output_tokens(target_characters, cast_count, float(request.target_minutes))
            + SINGLE_STAGE_OUTPUT_MARGIN
            <= provider_output_limit)


def dialogue_batch_limit(request: Any, *, schema_batching: bool, structured: bool, provider_output_limit: Any) -> int:
    """The most developments one dialogue call may write: six on the measured Anthropic route, three for other
    structured routes, one for the line protocol (docs/notes/ai-draft-pipeline.md)."""
    if not schema_batching:
        return 1
    if _measured_route(request, structured, provider_output_limit):
        return MEASURED_ROUTE_DIALOGUE_BATCH
    return draft_schedule.STRUCTURED_BATCH


def single_stage_header_tokens(cast_count: int) -> int:
    """Output tokens the title, cast introductions and outline take before the dialogue starts."""
    return _HEADER_BASE_TOKENS + _HEADER_TOKENS_PER_CAST * max(1, cast_count) + _HEADER_OUTLINE_TOKENS


def single_stage_plan(request: Any) -> dict[str, Any]:
    """The deterministic plan of a single-stage draft: one chapter owning one (final) development."""
    sections = deps.draft_theme_sections(request.theme)
    policy = deps.draft_outline_policy(request.target_minutes, request.theme)
    chapter = {"title": _CHAPTER_TITLE, "objective": str(policy["instruction"]), "beats": [_BEAT],
               "continuity_requirements": [], "opening_state": "", "closing_state": _CLOSING,
               "novelty_requirement": "", "chapter_id": "C1",
               "source_section_ids": [section["id"] for section in sections]}
    return {"title": "", "story_bible": "", "cast_contexts": {}, "chapters": [chapter],
            "_planning_fallback_used": False, "_planning_fallback_reason": "", "_source_sections": sections,
            "_author_ending": None, "_theme_adaptation": policy, "_single_stage": True}


def single_stage_developments(target_characters: int) -> tuple[list[list[str]], dict[str, int], int]:
    """(developments by chapter, planned targets, detail planning calls) in the shape the dialogue run expects."""
    return [[f"{SINGLE_STAGE_SOURCE}|{_BEAT}"]], {SINGLE_STAGE_SOURCE: target_characters}, 0


def single_stage_schema(developments_schema: dict[str, Any], aliases: list[str]) -> dict[str, Any]:
    """The dialogue response schema with the title, cast introductions and outline in front of the developments."""
    cast = strict_object({"cast": {"type": "string", "enum": sorted(aliases)}, "role": {"type": "string"},
                          "description": {"type": "string"}})
    return strict_object({"title": {"type": "string"}, "casts": {"type": "array", "items": cast},
                          "outline": {"type": "array", "items": {"type": "string"}},
                          **developments_schema["properties"]})


def single_stage_example(example: dict[str, Any], aliases: list[str]) -> dict[str, Any]:
    casts = [{"cast": alias, "role": "役割", "description": "この台本での立場と人柄を一〜二文で紹介する。"}
             for alias in aliases[:1]]
    return {"title": "台本タイトル", "casts": casts, "outline": ["導入で状況を示す。", "本編の出来事", "締め"], **example}


def without_header_lines(content: str) -> str:
    """The one-line-per-utterance body without its ::TITLE / ::CAST / ::OUTLINE lines."""
    return "\n".join(row for row in content.splitlines() if not _HEADER_LINE.fullmatch(row))


_PROTOCOL_MARKER = re.compile(r"::(?:SOURCE_END|SOURCE)\|?[A-Za-z0-9._-]*\|?|::(?:TITLE|CAST|OUTLINE)\|?")


_SEPARATORS = frozenset("\t\n\v\f\r\x1c\x1d\x1e\x85")


def one_line(value: str) -> str:
    """Line and paragraph breaks become one space; other control and invisible format characters (zero-width
    spaces, joiners, direction marks) are deleted; protocol markers are dropped."""
    kept = []
    for char in value:
        category = unicodedata.category(char)
        if char in _SEPARATORS or category in {"Zl", "Zp"}:
            kept.append(" ")
        elif category not in {"Cc", "Cf"}:
            kept.append(char)
    return " ".join(_PROTOCOL_MARKER.sub(" ", "".join(kept)).split())


def _clean(value: Any, limit: int) -> str:
    return one_line(deps.strip_draft_emojis(value))[:limit] if isinstance(value, str) else ""


def _closed_strings(node: Any) -> list[str]:
    return [item.value for item in getattr(node, "items", []) if item.closed and isinstance(item.value, str)]


def _schema_header(content: str) -> tuple[Any, list[dict[str, Any]], list[str]]:
    fields = scan_json_object(content).fields()
    title = fields.get("title")
    casts = fields.get("casts")
    rows = [item.materialize() for item in getattr(casts, "items", []) if item.kind == "object" and item.closed]
    return (title.value if title is not None and title.closed else None), rows, _closed_strings(fields.get("outline"))


def _legacy_header(content: str) -> tuple[Any, list[dict[str, Any]], list[str]]:
    title, rows, outline = None, [], []
    for line in content.splitlines():
        match = _HEADER_LINE.fullmatch(line)
        if not match:
            continue
        kind, rest = match.groups()
        if kind == "TITLE" and title is None:
            title = rest
        elif kind == "OUTLINE":
            outline.append(rest)
        elif kind == "CAST" and rest.count("|") >= 2:
            alias, role, description = rest.split("|", 2)
            rows.append({"cast": alias, "role": role, "description": description})
    return title, rows, outline


def single_stage_header(content: str, aliases: set[str]) -> dict[str, Any]:
    """Title, cast introductions and outline, each accepted on its own; missing or invalid parts stay empty."""
    text = str(content or "")
    title, rows, outline = (_schema_header(text) if text.lstrip().startswith("{") else _legacy_header(text))
    casts: dict[str, dict[str, str]] = {}
    for row in rows:
        alias = str(row.get("cast", "")).strip() if isinstance(row, dict) else ""
        description = _clean(row.get("description"), 400) if isinstance(row, dict) else ""
        if alias in aliases and description and alias not in casts:
            casts[alias] = {"role": _clean(row.get("role"), 60) or "登場人物", "description": description}
    return {"title": _clean(title, 80), "casts": casts,
            "outline": [item for item in (_clean(value, 200) for value in outline) if item][:8]}


def apply_single_stage_header(plan: dict[str, Any], header: dict[str, Any]) -> None:
    """Fill the plan from the accepted header; parts the model did not deliver keep the planning defaults."""
    if header.get("title"):
        plan["title"] = header["title"]
        plan["chapters"][0]["title"] = header["title"]
    if header.get("casts"):
        plan["cast_contexts"] = dict(header["casts"])
    if header.get("outline"):
        plan["story_bible"] = "\n".join(header["outline"])

