from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from server.modules.direction_fields import DIRECTION_KEYS, emoji_enabled_for_cast
from server.modules.ai_direction_line_prompt import uses_line_protocol
from server.modules.ai_direction_prompt import json_protocol_system
from server.modules.ai_direction_rows import parse_direction_rows
from server.modules.ai_direction_tags import without_leaked_tag_records
from server.modules.ai_direction_salvage import direction_record_extractor
from server.modules.llm_contracts import relaxed_transport_options, without_property
from server.modules.llm_tag_policy import TagReport
from server.registry import deps

def _parse(content: str) -> dict[str, list[str]]:
    records: dict[str, list[str]] = {}
    for raw in content.replace("\r", "").split("\n"):
        parts = [part.strip() for part in raw.split("|")]
        if len(parts) >= 2 and parts[0].startswith("L") and parts[0][1:].isdigit():
            records[parts[0]] = parts[1:]
    return records
def _record_values(parts: list[str], *, tags: bool = False) -> dict[str, str]:
    return deps.parse_direction_values(parts, tags=tags)


def _records_schema(items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": {"records": {"type": "array", "items": items}},
            "required": ["records"], "additionalProperties": False}


def _direction_contract(rows: list[dict[str, Any]], expression_control: str = "emoji", simultaneous_cues: bool = False):
    # The sent schema must not depend on the chunk: Anthropic invalidates its prompt cache when output_config.format
    # changes, so the line aliases are enforced by LlmRecordContract.aliases (record validation), not by a schema enum.
    aliases = [str(row["alias"]) for row in rows]
    nullable = {"type": ["string", "null"]}
    expression_key = "tags" if expression_control == "tags" else "emoji"
    base_keys = ["base"] if expression_control == "tags" else []  # only a tags job proposes a base delivery
    schema = deps.strict_object({
        "line": {"type": "string"}, expression_key: nullable, **{key: nullable for key in base_keys},
        "rate": nullable, "gap": nullable, "direction": nullable, "cue": nullable,
    })
    def legacy(content):
        return [{"line": alias, **deps.parse_direction_values(parts, tags=expression_control == "tags")} for alias, parts in _parse(content).items()]
    tags_only = {}
    if expression_control == "tags":
        # Optional fields where the transport allows it (Ollama format); strict structured outputs need every key present.
        if not simultaneous_cues:  # offered a cue key, a model writes its tag proposals there
            schema = without_property(schema, "cue")
        # The sent schemas offer no base key (2026-12-11); the validation schema keeps it for a model that writes one.
        strict_schema = without_property(schema, "base")
        schema = {**schema, "required": ["line"]}
        tags_only = {
            **relaxed_transport_options(_records_schema(strict_schema)),
            "response_schema_override": _records_schema({**strict_schema, "required": ["line"]}),
            "record_extractor": direction_record_extractor(frozenset(aliases)), "schema_system": json_protocol_system,
        }
    return deps.LlmRecordContract(
        "ai-direction-tags" if expression_control == "tags" else "ai-direction", 1, schema, "line", frozenset(aliases),
        legacy_suffix="既定のL番号|項目名=値形式で返す。", legacy_parser=legacy, **tags_only,
    )


def _project_direction_records(records) -> str:
    return "\n".join(f"{row['line']}|" + "|".join(
        f"{key}={row[key]}" for key in DIRECTION_KEYS if row.get(key) is not None
    ) for row in records)


def _response_token_limit(rows: list[dict[str, Any]]) -> int:
    source_characters = sum(len(str(row["text"])) + len(str(row["stage"])) for row in rows)
    return min(4096, max(384, 256 + source_characters + (len(rows) * 64)))
def _direction_number(value: str, lower: float, upper: float, *, clamp: bool) -> float | None:
    return deps.direction_number(value, lower, upper, clamp=clamp)


def _enforce_patch_tutting(patch: dict[str, Any], row: dict[str, Any]) -> None:
    if "text" not in patch:
        return
    direction = str(patch.get("stageDirection", row.get("stage", "")))
    patch["text"] = deps.enforce_tutting_intent(str(patch["text"]), direction)


def _directed_emoji_text(
    request: deps.AiDirectionRequest,
    source: str,
    emoji_value: str,
    allowed: set[str],
) -> str | None:
    has_existing_emoji = deps.strip_irodori_expression_emojis(source) != source
    if request.overwrite_existing:
        source = deps.strip_irodori_expression_emojis(source)
    if has_existing_emoji and not request.overwrite_existing:
        return source
    if not emoji_value:
        return source
    return deps.apply_llm_emoji_anchor_proposals(source, emoji_value, allowed)


def _performance_patch(
    request: deps.AiDirectionRequest,
    row: dict[str, Any],
    values: dict[str, str],
    allowed: set[str],
    *,
    tag_report: TagReport | None = None,
    tags_complete: bool = True,
) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if request.emoji_expressions and emoji_enabled_for_cast(request, str(row.get("character_id", ""))):
        text = _directed_emoji_text(request, str(row["text"]), values.get("emoji", "").strip(), allowed)
        if text is not None and text != row["text"]:
            patch["text"] = text
    without_emoji = request.model_copy(update={"emoji_expressions": False})
    patch.update(deps.validated_direction_patch(without_emoji, row,
                                                {key: value for key, value in values.items() if key != "emoji"},
                                                allowed, character_id=str(row.get("character_id", "")),
                                                tag_report=tag_report, tags_complete=tags_complete))
    _enforce_patch_tutting(patch, row)
    return patch


def _request_text(
    request: deps.AiDirectionRequest,
    rows: list[dict[str, Any]],
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    cast_context: list[dict[str, Any]] | None = None,
    *,
    job_id: str,
    debug_response_path: Path,
    on_progress: Callable[[str], None] | None = None,
    benchmark_prompt_order: str = "cache-first",
    benchmark_seed: int | None = None,
    simultaneous_cues: bool = False,
    tag_kinds: frozenset[str] | None = None,
) -> str:
    return _request_response(
        request, rows, before, after, cast_context, job_id=job_id, debug_response_path=debug_response_path,
        on_progress=on_progress, benchmark_prompt_order=benchmark_prompt_order, benchmark_seed=benchmark_seed,
        simultaneous_cues=simultaneous_cues, tag_kinds=tag_kinds,
    )[0]


def _request_response(
    request: deps.AiDirectionRequest,
    rows: list[dict[str, Any]],
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    cast_context: list[dict[str, Any]] | None = None,
    *,
    job_id: str,
    debug_response_path: Path,
    on_progress: Callable[[str], None] | None = None,
    benchmark_prompt_order: str = "cache-first",
    benchmark_seed: int | None = None,
    simultaneous_cues: bool = False,
    tag_kinds: frozenset[str] | None = None,
) -> tuple[str, str]:
    """The projected records and, on a cut-off tags response, the line whose last tag record is incomplete."""
    expression_control = str(getattr(request, "expression_control", "emoji"))
    system, user = deps.build_direction_prompt(
        request,
        rows,
        before,
        after,
        cast_context,
        benchmark_prompt_order=benchmark_prompt_order,
        tag_kinds=tag_kinds,
    )
    if simultaneous_cues:
        system = re.sub(r"使う項目は([a-z, ]+?)だけ", r"使う項目は\1, cueだけ", system, count=1)
        system += "\nAI台本専用の同時発話候補も同じ応答で判定する。明確な掛け声・一斉反応など、同時に始める連続2〜8行の各レコードへ `cue=SIM:S1` を追加する。台本が複数キャストの同時発話を説明・宣言し、その直後の連続行で実演している場合、該当する異なるキャストの各行にはcueを必ず付ける。同じ候補には同じ短いマーカーを使い、独白・内心には付けない。通常行にはcueフィールドを書かない。演技の他フィールドはcueの有無と独立して必ず提案する。"
    line_protocol = uses_line_protocol(request)
    streamed_records = []
    def publish(records):
        streamed_records.extend(records)
        callback = on_progress or (lambda streamed: deps.update_draft_job(
            job_id, receivedCharacters=len(streamed), receivedRecords=len(_parse(streamed))))
        callback(_project_direction_records(streamed_records))
    result = deps.complete_records(
        request,
        contract=replace(_direction_contract(rows, expression_control, simultaneous_cues), text_only=line_protocol),
        system=system,
        user=user,
        max_tokens=_response_token_limit(rows),
        stream=True,
        debug_response_path=debug_response_path,
        on_records=publish,
        should_cancel=lambda: deps.draft_cancel_requested(job_id),
        job_id=job_id,
        benchmark_seed=benchmark_seed,
    )
    if expression_control == "tags":
        parsed = parse_direction_rows(result.raw_response, partial=bool(result.transport.partial))
        if parsed.values:  # a pipe-format response: read row by row, whatever the field order
            texts = {str(row["alias"]): str(row["text"]) for row in rows}
            for alias, values in parsed.values.items():
                if line_protocol and "direction" in values:
                    values["direction"] = without_leaked_tag_records(values["direction"], texts.get(alias, ""))
            records = [{"line": alias, **values} for alias, values in parsed.values.items()]
            return _project_direction_records(records), parsed.tags_cut_alias
        if line_protocol and not result.records:  # every row is required, so an answer without one is unusable
            raise deps.TransportFailure("invalid_response", "response")
    if not result.records and "degeneration_stop" in result.transport.warnings:
        # The stream degenerated (e.g. a whitespace run) before any record: nothing usable remains, so the chunk
        # fails like an empty response instead of completing with no proposals.
        raise deps.TransportFailure("invalid_response", "response")
    return _project_direction_records(result.records), ""
