from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from typing import Any

from server.modules.base_delivery_proposals import BaseProposal, base_delivery_patch, parse_base_proposal
from server.modules.direction_tags import directed_tag_text, directed_tags
from server.modules.tag_duplicates import without_redundant_tags
from server.modules.llm_expression_mode import enabled_tag_kinds
from server.modules.llm_tag_policy import TagReport, direction_prose
from server.modules.speech_rate_range import speech_rate_range
from server.modules.v5_pace import rate_band_prompt
from server.registry import deps


V41_DIRECTION_KEYS = ("emoji", "tags", "rate", "gap", "direction", "cue")
DIRECTION_KEYS = ("emoji", "tags", "base", "rate", "gap", "direction", "cue")  # base exists on tags jobs only


def _field_separator(keys: tuple[str, ...]) -> re.Pattern[str]:
    # Models pad the separator with spaces, write it full-width or as a literal backslash-n; the next key name is what
    # proves it is a separator.
    return re.compile(rf"\s*(?:[|｜]+|;|\\n)\s*(?=(?:{'|'.join(keys)})\s*[=＝])", re.IGNORECASE)


def _text_boundary(keys: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(rf"\s*(?:[|｜]+|\\n)\s*(?=(?:{'|'.join(keys)})\s*[=＝])", re.IGNORECASE)


def _json_direction_key(keys: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(
        r'(?P<boundary>[,、}\])））」』"「『]+)\s*'
        rf'(?P<key>{"|".join(keys)})(?:["」』])?\s*:'
    )


# v4.1 parsing never knows `base`: its patterns are the ones from before the base delivery existed.
FIELD_SEPARATOR = _field_separator(V41_DIRECTION_KEYS)
JSON_DIRECTION_KEY = _json_direction_key(V41_DIRECTION_KEYS)
TAGS_FIELD_SEPARATOR = _field_separator(DIRECTION_KEYS)
_TEXT_BOUNDARY = _text_boundary(V41_DIRECTION_KEYS)
_TAGS_TEXT_BOUNDARY = _text_boundary(DIRECTION_KEYS)
_FIELD_ITEM = re.compile(r"\s*([A-Za-z]+)\s*[=＝](.*)", re.DOTALL)
TAGS_JSON_DIRECTION_KEY = _json_direction_key(DIRECTION_KEYS)
CUE_MARKER = re.compile(r"^SIM:[A-Za-z0-9_-]{1,24}$")
CURRENT_INTERRUPTION = re.compile(r"割り込|食い気味|畳み掛|被せ|かぶせ|遮る|遮って|言葉を挟")
REVERB_EMOJI = "📢"
REVERB_INTENT = re.compile(r"エコー|リバーブ|残響")
REVERB_NEGATION = re.compile(
    r"(?:エコー|リバーブ|残響)(?:を)?(?:使わない|かけない|掛けない|避ける|なし|不要|禁止)"
)


@dataclass(frozen=True)
class PerformanceDirectionPolicy:
    emoji: bool
    speech_rate: bool
    gap: bool
    direction: bool
    cue: bool
    negative_gap: bool
    overwrite_existing: bool
    allowed_emojis: frozenset[str]
    speech_rate_min: float
    speech_rate_max: float
    gap_min: float
    gap_max: float
    emoji_enabled_by_cast: dict[str, bool]
    expression_control: str = "emoji"
    tag_kinds_by_cast: dict[str, frozenset[str]] = dataclass_field(default_factory=dict)
    tag_default_kinds: frozenset[str] = frozenset()
    lift_line_start_base: bool = False  # AI draft, AI direction and script assistant (the line assistant proposes no tags)


def performance_direction_policy(request: Any) -> PerformanceDirectionPolicy:
    """Normalize draft, direction, and line-assistant settings into one contract."""
    if hasattr(request, "performance_speech_rate_min"):
        cast_policy = {
            cast_id: emoji_enabled_for_cast(request, cast_id) for cast_id in request.character_ids
        }
        speech_rate = gap = direction = True
        cue = bool(request.simultaneous_cues)
        negative_gap = bool(request.overlapping_speech)
        overwrite = True
        rate_min, rate_max = request.performance_speech_rate_min, request.performance_speech_rate_max
        gap_min, gap_max = request.performance_gap_min, request.performance_gap_max
        allowed = request.allowed_emojis
    elif hasattr(request, "line_ids"):
        cast_policy = {
            cast_id: emoji_enabled_for_cast(request, cast_id)
            for cast_id in getattr(request, "cast_settings", {})
        }
        speech_rate = bool(request.speech_rate)
        gap = bool(request.gap_seconds)
        direction = bool(request.stage_direction)
        cue = bool(getattr(request, "allow_negative_gap", False))
        negative_gap = cue
        overwrite = bool(request.overwrite_existing)
        rate_min, rate_max = request.speech_rate_min, request.speech_rate_max
        gap_min, gap_max = request.gap_min, request.gap_max
        allowed = request.allowed_emojis
    else:
        cast_policy = {str(request.character_id): bool(request.emoji_expressions)}
        speech_rate = gap = direction = True
        cue = False
        negative_gap = False
        overwrite = True
        rate_min, rate_max = speech_rate_range(getattr(request, "expression_control", "emoji") == "tags")
        gap_min, gap_max = 0.0, 5.0
        allowed = deps.IRODORI_EMOJIS
    expression_control = str(getattr(request, "expression_control", "emoji"))
    tags_job = expression_control == "tags"
    # Every feature that proposes tags lifts (no base field is asked for since 2026-12-11); the line assistant does not.
    lift_base = isinstance(request, (deps.AiDirectionRequest, deps.DraftRequest, deps.ScriptAssistantRequest))
    # AI direction (requires_job_tag_item) applies job-level kinds behind each cast's switch; the draft, script assistant
    # and line assistant screens send the per-cast switches alone.
    tag_policy = {cast_id: enabled_tag_kinds(request, cast_id) for cast_id in cast_policy}
    if tags_job:
        # A tags job never carries emoji: the emoji flags are ignored and the allowed set is empty.
        cast_policy = {cast_id: False for cast_id in cast_policy}
        allowed = ()
    emoji = not tags_job and (bool(request.emoji_expressions) or any(cast_policy.values()))
    return PerformanceDirectionPolicy(
        emoji=emoji,
        speech_rate=speech_rate,
        gap=gap,
        direction=direction,
        cue=cue,
        negative_gap=negative_gap,
        overwrite_existing=overwrite,
        allowed_emojis=frozenset(ai_allowed_emojis(request, allowed)),
        speech_rate_min=rate_min,
        speech_rate_max=rate_max,
        gap_min=gap_min,
        gap_max=gap_max,
        emoji_enabled_by_cast=cast_policy,
        expression_control=expression_control,
        lift_line_start_base=lift_base,
        tag_kinds_by_cast=tag_policy,
        tag_default_kinds=enabled_tag_kinds(request, "") if tags_job else frozenset(),
    )


def explicit_reverb_request_text(request: Any) -> str:
    """Return only request-local author text that may authorize AI reverb."""
    if hasattr(request, "instruction"):
        return str(request.instruction)
    if hasattr(request, "keywords"):
        return f"{request.keywords}\n{getattr(request, 'character_context', '')}"
    if hasattr(request, "theme") and hasattr(request, "character_ids"):
        return str(request.theme)
    return ""


def ai_reverb_explicitly_requested(request: Any) -> bool:
    """Require an affirmative request-local acoustic instruction for AI-authored reverb."""
    text = re.sub(r"\s+", "", explicit_reverb_request_text(request))
    return bool(REVERB_INTENT.search(REVERB_NEGATION.sub("", text)))


def ai_allowed_emojis(request: Any, allowed: Any) -> set[str]:
    """Apply request-local AI policy without changing manual emoji support."""
    permitted = set(allowed).intersection(deps.AI_PROPOSABLE_EMOJIS)
    if not ai_reverb_explicitly_requested(request):
        permitted.discard(REVERB_EMOJI)
    return permitted


def performance_direction_prompt_rules(policy: PerformanceDirectionPolicy) -> str:
    allowed = "、".join(sorted(policy.allowed_emojis)) or "なし"
    negative_gap = (
        "gapの負値は、次行が先行行の終了前に始まる被せ・割り込みだけに使い、先行行へ設定する。"
        if policy.negative_gap else "gapに負値を書かない。"
    )
    cue = (
        "cueは異なるキャストの連続2〜8行の全文同時開始だけに同じSIM:S1形式を使う。"
        if policy.cue else "cueはNONEにする。"
    )
    if policy.expression_control == "tags":
        # No cue placeholder when cues are off, and an empty field is left out, not spelled NONE (2026-12-11).
        return (
            f"{deps.tag_field_rules(policy)}"
            f"rateは{policy.speech_rate_min:.2f}〜{policy.speech_rate_max:.2f}、"
            f"gapは{policy.gap_min:.2f}〜{policy.gap_max:.2f}。"
            f"{rate_band_prompt(policy.speech_rate_min, policy.speech_rate_max) if policy.speech_rate else ''}"
            "directionは肯定形の簡潔な演技指示。"
            f"{negative_gap}{cue if policy.cue else ''}各フィールドは独立して返し、値がない項目はNONEなどの代わりの値を書かずに省略する"
            "（全項目が必須の出力形式ではnullにする）。"
        )
    return (
        f"{deps.emoji_field_rules(policy)}"
        f"許可EMOJI: {allowed}。rateは{policy.speech_rate_min:.2f}〜{policy.speech_rate_max:.2f}、"
        f"gapは{policy.gap_min:.2f}〜{policy.gap_max:.2f}。directionは肯定形の簡潔な演技指示。"
        f"{negative_gap}{cue}各フィールドは独立して返し、不明ならNONEまたは省略する。"
    )


def emoji_enabled_for_cast(request: Any, character_id: str) -> bool:
    settings = getattr(request, "cast_settings", {})
    cast_setting = settings.get(character_id) if isinstance(settings, dict) else None
    if getattr(request, "expression_control", "emoji") == "tags":
        return False  # a tags job never carries emoji, whatever the emoji flags say
    return bool(cast_setting.emoji_expressions if cast_setting is not None else request.emoji_expressions)


def emoji_enabled_for_request(request: Any) -> bool:
    return any(emoji_enabled_for_cast(request, cast_id) for cast_id in request.character_ids)


def parse_direction_values(parts: list[str] | str, *, tags: bool = False) -> dict[str, str]:
    """Parse known fields independently; later duplicates never replace the first. Only a tags job knows `base`."""
    source = parts if isinstance(parts, list) else [parts]
    separator_pattern, known = (TAGS_FIELD_SEPARATOR, DIRECTION_KEYS) if tags else (FIELD_SEPARATOR, V41_DIRECTION_KEYS)
    values: dict[str, str] = {}
    for part in source:
        for field in separator_pattern.split(part):
            item = _FIELD_ITEM.fullmatch(field)
            key = item.group(1).lower() if item else ""
            if item and key in known and key not in values:
                values[key] = item.group(2).strip().rstrip("|｜").rstrip()
    return values


def split_direction_payload(payload: str, *, tags: bool = False) -> tuple[str, str | None]:
    """Split a record body into spoken text and its direction fields; the second part is None when there are none.

    The fields start at "||", or at a single "|" (or full-width "｜", or a literal backslash-n) that is followed by a known
    key and "=", because small models drop one bar. Without either marker the whole body is spoken text.
    """
    keyed = (_TAGS_TEXT_BOUNDARY if tags else _TEXT_BOUNDARY).search(payload)
    double = payload.find("||")
    if keyed is not None and (double < 0 or keyed.start() <= double):
        return payload[:keyed.start()], payload[keyed.end():]
    if double >= 0:
        return payload[:double], payload[double + 2:]
    return payload, None


def recover_leaked_json_direction(text: str, values: dict[str, str], *, tags: bool = False) -> tuple[str, dict[str, str]]:
    """Detach an unmistakable JSON-field tail that leaked into spoken text."""
    matches = list((TAGS_JSON_DIRECTION_KEY if tags else JSON_DIRECTION_KEY).finditer(text))
    if len({match.group("key") for match in matches}) < 2:
        return text, values
    start = matches[0].start()
    cleaned = text[:start].rstrip().rstrip(',、"」』）)]}').rstrip()
    if not cleaned:
        return text, values
    recovered = dict(values)
    for index, match in enumerate(matches):
        key = match.group("key")
        if key in recovered:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        raw = text[match.end():end].strip().strip(',"「」『』').strip()
        if raw and raw.lower() != "null":
            recovered[key] = raw
    return cleaned, recovered


def parse_canonical_direction_record(line: str, *, prefix: str) -> dict[str, Any] | None:
    match = re.fullmatch(rf"{re.escape(prefix)}\|(.+)", line)
    spoken, direction = split_direction_payload(match.group(1)) if match else ("", None)
    if direction is None or not spoken.strip() or not direction.strip():
        return None
    text, values = recover_inline_emoji_anchor(
        deps.strip_draft_emojis(spoken).strip(), parse_direction_values(direction)
    )
    return {"text": text, "direction_values": values} if text else None


def _leaked_anchor_split(text: str) -> tuple[str, str, str] | None:
    """(spoken text, emoji run, anchor) of a trailing ``EMOJI@anchor`` annotation a model leaked into spoken text."""
    at = text.rfind("@")
    if at <= 0 or at == len(text) - 1:
        return None
    before, anchor = text[:at], text[at + 1:].strip()
    remaining = before
    reversed_emojis: list[str] = []
    catalog = sorted(deps.IRODORI_EMOJIS, key=len, reverse=True)
    while remaining:
        emoji = next((item for item in catalog if remaining.endswith(item)), None)
        if emoji is None:
            break
        reversed_emojis.append(emoji)
        remaining = remaining[:-len(emoji)]
    if not reversed_emojis:
        return None
    return remaining.rstrip(), "".join(reversed(reversed_emojis)), anchor


def drop_leaked_emoji_anchor(text: str) -> str:
    """A tags job carries no emoji: remove a leaked trailing ``EMOJI@anchor`` annotation and keep the spoken text."""
    split = _leaked_anchor_split(text)
    return text if split is None else split[0]


def recover_inline_emoji_anchor(text: str, values: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Move a model-leaked trailing ``EMOJI@anchor`` annotation out of spoken text."""
    split = _leaked_anchor_split(text)
    if split is None:
        return text, values
    cleaned, emojis, anchor = split
    recovered = f"{emojis}@{anchor}"
    result = dict(values)
    current = str(result.get("emoji", "")).strip()
    if "@" not in current and anchor in cleaned:
        result["emoji"] = recovered
    return cleaned, result


def direction_number(value: str, lower: float, upper: float, *, clamp: bool) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if clamp:
        return max(lower, min(upper, number))
    return number if lower <= number <= upper else None


def validated_direction_patch(
    request: Any,
    row: dict[str, Any],
    values: dict[str, str],
    allowed: set[str],
    *,
    character_id: str = "",
    tag_report: TagReport | None = None,
    tags_complete: bool = True,
) -> dict[str, Any]:
    """Apply the shared AI-direction field rules without making completeness atomic."""
    policy = replace(performance_direction_policy(request), allowed_emojis=frozenset(allowed))
    patch = apply_performance_direction(
        policy, row, values, character_id=character_id, tag_report=tag_report, tags_complete=tags_complete,
    )
    # Group-level callers validate cue completeness and adjacency separately.
    patch.pop("simultaneous_marker", None)
    return patch


def _drop_redundant_tags(patch: dict[str, Any], row: dict[str, Any]) -> None:
    """v5 tags jobs: a repeated identical tag and a leading tag equal to the final base delivery are meaningless (spec 17.1 item 15)."""
    if "text" not in patch and "baseDelivery" not in patch:
        return
    source = str(row["text"])
    final_base = patch["baseDelivery"] if "baseDelivery" in patch else row.get("baseDelivery")
    cleaned = without_redundant_tags(str(patch.get("text", source)), final_base)
    if cleaned != source and cleaned.strip():
        patch["text"] = cleaned
    else:
        patch.pop("text", None)


def apply_performance_direction(
    policy: PerformanceDirectionPolicy,
    row: dict[str, Any],
    values: dict[str, str],
    *,
    character_id: str = "",
    tag_report: TagReport | None = None,
    tags_complete: bool = True,
) -> dict[str, Any]:
    """Apply independently valid fields while leaving rejected siblings untouched."""
    patch: dict[str, Any] = {}
    kinds = frozenset()
    if policy.expression_control == "tags":
        kinds = policy.tag_kinds_by_cast.get(character_id, policy.tag_default_kinds)
    if kinds:
        # The AI's own base wins; otherwise a line-start delivery tag may become the base (spec 10, tag kinds per job).
        quiet_proposal = parse_base_proposal(values.get("base"))  # the decision only; the report comes below
        directed, lifted = directed_tags(
            str(row["text"]), values.get("tags", ""), overwrite=policy.overwrite_existing,
            complete=tags_complete, report=tag_report, kinds=kinds, current_base=row.get("baseDelivery"),
            base_proposal=quiet_proposal, lift_base=policy.lift_line_start_base and "expression" in kinds,
        )
        if directed is not None:
            patch["text"] = directed
        if "expression" in kinds:
            reported = parse_base_proposal(values.get("base"), report=tag_report)  # dropped parts are reported in every branch
            proposal = reported if lifted is None else BaseProposal(tuple(lifted))
            patch.update(base_delivery_patch(row.get("baseDelivery"), proposal, overwrite=policy.overwrite_existing))
        elif str(values.get("base", "")).strip() not in {"", "NONE"} and tag_report is not None:
            tag_report.dropped.append((str(values.get("base")), "kind_disabled"))
        _drop_redundant_tags(patch, row)
    emoji_allowed = policy.emoji and policy.emoji_enabled_by_cast.get(character_id, policy.emoji)
    proposal = values.get("emoji", "").strip()
    if emoji_allowed and proposal not in {"", "NONE"}:
        source = str(row["text"])
        directed = deps.apply_llm_emoji_anchor_proposals(source, proposal, set(policy.allowed_emojis))
        if directed is not None and directed != source:
            patch["text"] = directed
    for key, target, enabled, lower, upper in (
        ("rate", "speechRate", policy.speech_rate, policy.speech_rate_min, policy.speech_rate_max),
        ("gap", "gapSeconds", policy.gap, policy.gap_min, policy.gap_max),
    ):
        value = values.get(key, "").strip()
        if enabled and value:
            number = direction_number(value, lower, upper, clamp=key == "rate")
            if number is not None:
                patch[target] = number
    direction = direction_prose(deps.strip_draft_emojis(values.get("direction", "")), policy.expression_control).strip()
    if policy.direction and direction not in {"", "NONE"}:
        if deps.prohibited_negative_tts_caption_reason(direction) is None:
            patch["stageDirection"] = direction
    cue = values.get("cue", "").strip()
    if policy.cue and CUE_MARKER.fullmatch(cue):
        patch["simultaneous_marker"] = cue
    return patch


def normalize_negative_gap_ownership(
    records: list[tuple[dict[str, Any], dict[str, str]]], *, default_gap: float,
    following_row: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Move a current-line interruption offset onto the preceding stored edge."""
    normalized = [dict(values) for _row, values in records]
    for index in range(1, len(records)):
        row, _values = records[index]
        values = normalized[index]
        gap = direction_number(values.get("gap", ""), -30, 9999, clamp=False)
        acting = f"{values.get('direction', '')} {row.get('text', '')}"
        if gap is None or gap >= 0 or not CURRENT_INTERRUPTION.search(acting):
            continue
        normalized[index - 1]["gap"] = str(gap)
        existing = direction_number(str(row.get("gap", "")), 0, 9999, clamp=False)
        normalized[index]["gap"] = str(default_gap if existing is None else existing)
    # Apply after ownership correction: gap belongs to the edge to the next
    # spoken row, including a following chapter/chunk when one is available.
    following = [row for row, _values in records[1:]] + [following_row or {}]
    for (row, _values), values, next_row in zip(records, normalized, following):
        _normalize_same_speaker_gap(row, next_row, values)
    return normalized


def _normalize_same_speaker_gap(row, next_row, values) -> None:
    speaker = row.get("character_id")
    gap = direction_number(values.get("gap", ""), -30, 9999, clamp=False)
    if speaker and speaker == next_row.get("character_id") and gap is not None and gap < 0:
        values["gap"] = "0"


def usable_integrated_field_count(request: Any, line: dict[str, Any]) -> int:
    values = line.get("integrated_direction")
    if not isinstance(values, dict):
        return 0
    text = str(line.get("text", ""))
    count = 0
    allowed = ai_allowed_emojis(request, request.allowed_emojis)
    emoji = str(values.get("emoji", "")).strip()
    character_id = str(line.get("character_id", ""))
    if emoji_enabled_for_cast(request, character_id) and emoji not in {"", "NONE"}:
        count += deps.apply_llm_emoji_anchor_proposals(text, emoji, allowed) is not None
    if kinds := enabled_tag_kinds(request, character_id):
        count += directed_tag_text(text, str(values.get("tags", "")), overwrite=True, complete=True, kinds=kinds) is not None
        if "expression" in kinds:
            count += bool(base_delivery_patch(None, parse_base_proposal(values.get("base")), overwrite=True))
    rate = str(values.get("rate", "")).strip()
    if rate:
        count += direction_number(rate, request.performance_speech_rate_min, request.performance_speech_rate_max, clamp=True) is not None
    gap = str(values.get("gap", "")).strip()
    if gap:
        count += direction_number(gap, request.performance_gap_min, request.performance_gap_max, clamp=False) is not None
    direction = direction_prose(
        deps.strip_draft_emojis(str(values.get("direction", ""))), getattr(request, "expression_control", "emoji")
    ).strip()
    if direction not in {"", "NONE"}:
        count += deps.prohibited_negative_tts_caption_reason(direction) is None
    cue = str(values.get("cue", "")).strip()
    if request.simultaneous_cues and CUE_MARKER.fullmatch(cue):
        count += 1
    return count


deps.register(__name__, [
    "CUE_MARKER", "PerformanceDirectionPolicy", "ai_allowed_emojis", "ai_reverb_explicitly_requested",
    "apply_performance_direction", "direction_number",
    "emoji_enabled_for_cast", "emoji_enabled_for_request", "normalize_negative_gap_ownership",
    "performance_direction_policy",
    "performance_direction_prompt_rules",
    "parse_canonical_direction_record", "parse_direction_values", "recover_inline_emoji_anchor",
    "recover_leaked_json_direction", "split_direction_payload", "drop_leaked_emoji_anchor",
    "usable_integrated_field_count",
    "validated_direction_patch",
])
