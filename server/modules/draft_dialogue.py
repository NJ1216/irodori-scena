from __future__ import annotations

from server.app_deps import os, Path, Any, Callable
from server.registry import deps
from server.modules.dialogue_text_hygiene import cast_speaker_names, join_text_breaks
from server.modules.draft_scoped_protocol import parse_scoped_dialogue
from server.modules.draft_single_stage import (
    SINGLE_STAGE_MAXIMUM_RATIO, single_stage_header, single_stage_header_tokens, single_stage_line_characters,
    single_stage_schema, without_header_lines,
)
from server.modules.draft_call_fit import fit_dialogue_request
from server.modules.draft_history_fit import compact_ledger, fit_history
from server.modules.draft_dialogue_prompt import (
    KEPT_LINE_FIELDS, DialogueExpression, dialogue_expression, dialogue_system_prompt, dialogue_user_message,
)
from server.modules.draft_scene_length import add_scene_length_rule, uses_scene_length_rule
from server.modules.draft_stream_recovery import stopped_stream_records, without_object_break
from server.modules.draft_tag_lines import finish_tag_lines
from server.modules.direction_fields import DIRECTION_KEYS, V41_DIRECTION_KEYS
from server.modules.llm_contracts import relaxed_transport_options, without_property
from server.modules.llm_degeneration import collapse_repeated_runs
from server.modules.llm_token_ratio import runs_locally
from server.modules.llm_tag_policy import strip_tag_markup
from server.modules.partial_json import extract_source_lines

def _schema_dialogue(records: tuple[dict[str, Any], ...], *, tags: bool = False) -> dict[str, Any]:
    """Convert independently validated schema records without losing ownership."""
    lines = []
    for record in map(without_object_break, records):
        speaker = str(record.get("speaker") or "").strip()  # None: a rejected owner (a conflicting name column)
        text = collapse_repeated_runs(str(record.get("text", ""))).strip()
        source = str(record.get("source") or "").strip()
        if not speaker or not text:
            continue
        values = {key: record.get(key) for key in (DIRECTION_KEYS if tags else V41_DIRECTION_KEYS)
                  if record.get(key) is not None}
        text, values = deps.recover_leaked_json_direction(text, values, tags=tags)
        if not text:
            continue
        line = {"character_id": speaker, "text": text, "development_id": source,
                "integrated_direction_attempted": True}
        if record.get("source_complete") is True:
            line["source_complete"] = True
        if values:
            line["integrated_direction"] = values
            line["integrated_direction_source_text"] = text
        lines.append(line)
    for index, line in enumerate(lines):
        line["integrated_direction_origin"] = f"R{index + 1}"
        line["integrated_direction_next_origin"] = f"R{index + 2}" if index + 1 < len(lines) else "END"
    return {"lines": lines, "_completed_sources": list(dict.fromkeys(
        row["source"] for row in records if row.get("source_complete") and row.get("source")))}
def _schema_stream_enabled(request: deps.DraftRequest) -> bool:
    if os.getenv("SCENA_DISABLE_STRUCTURED_OUTPUT", "").strip() == "1":
        return False
    if deps.ollama_structured_enabled(request):
        return True
    capabilities = deps.resolve_llm_capabilities(request.provider, request.base_url, request.model)
    structured = capabilities.get("structuredOutput") if isinstance(capabilities, dict) else None
    streaming = structured.get("streaming") if isinstance(structured, dict) else None
    return isinstance(streaming, dict) and streaming.get("state") in {"constrained", "schema_validated"}

def _as_packet_chapters(chapter: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    return chapter if isinstance(chapter, list) else [chapter]


def _tags_contract_options(
    tags_job: bool, cues: bool, line_schema: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Tags jobs only (v4.1 payloads stay byte-identical): the strict schema for strict transports, the relaxed line schema
    (only speaker and text required) for Ollama's native format, and the degeneration stop. The line schema carries `cue`
    only when the job uses simultaneous cues; a model that is offered it writes its tags there."""
    if not tags_job:
        return {}, line_schema
    if not cues:
        line_schema = without_property(line_schema, "cue")
    # No base key is offered (owner decision 2026-12-11): the line-start delivery tag becomes the base. A base a model
    # still writes is accepted, since the validation schema keeps the key.
    line_schema = without_property(line_schema, "base")
    options = relaxed_transport_options(deps.dialogue_developments_schema(line_schema))
    # Anthropic accepts optional properties: a line leaves out its empty base, gap and cue instead of writing each one
    # as null, while the usually filled fields stay required (KEPT_LINE_FIELDS). A missing field is read like null.
    kept = ("speaker", "text", *KEPT_LINE_FIELDS)
    optional_line = {**line_schema, "required": [key for key in line_schema["properties"] if key in kept],
                     "properties": {key: (value if key in kept else {"type": "string"})
                                    for key, value in line_schema["properties"].items()}}
    options["optional_response_schema_override"] = deps.dialogue_developments_schema(optional_line)
    # Ollama: a field the schema lets a model skip was read as one it need not write (rate and gap went missing), so only
    # the rare cue stays optional.
    return options, {**line_schema, "required": [key for key in line_schema["properties"] if key != "cue"]}


def _line_fields(expression: DialogueExpression) -> list[str]:
    """The optional per-line fields a model proposes; only a tags job proposes a base delivery."""
    return [expression.field, "base"] if expression.tags_job else [expression.field]


def _speaker_maps(
    cast_alias_by_id: dict[str, str], cast_context: list[dict[str, Any]],
) -> tuple[set[str], dict[str, str]]:
    """Speakers a model may name and their cast aliases; a cast name (display name, or a profile name such as the given
    name) that belongs to one cast member only resolves too."""
    allowed_speakers = set(cast_alias_by_id.values()) | set(cast_alias_by_id)
    speaker_aliases = {alias: alias for alias in cast_alias_by_id.values()}
    speaker_aliases.update(cast_alias_by_id)
    names = cast_speaker_names(cast_context, "cast")
    owners: dict[str, set[str]] = {}
    for alias, values in names.items():
        for name in values:
            owners.setdefault(name, set()).add(alias)
    for name, aliases in owners.items():
        if len(aliases) == 1 and name not in speaker_aliases:
            allowed_speakers.add(name)
            speaker_aliases[name] = next(iter(aliases))
    return allowed_speakers, speaker_aliases


def _dialogue_contract(
    request: deps.DraftRequest,
    expression: DialogueExpression,
    *,
    cast_alias_by_id: dict[str, str],
    cast_context: list[dict[str, Any]],
    development_ids: list[str],
    single_stage: bool = False,
) -> deps.LlmRecordContract:
    tags_job, field, fields = expression.tags_job, expression.field, _line_fields(expression)
    allowed_speakers, speaker_aliases = _speaker_maps(cast_alias_by_id, cast_context)
    speaker_names = cast_speaker_names(cast_context, "cast")

    def legacy_dialogue(content):
        parsed = parse_scoped_dialogue(
            without_header_lines(content) if single_stage else content, allowed_speakers=allowed_speakers, speaker_aliases=speaker_aliases,
            expression_control=request.expression_control, speaker_names=speaker_names,
            # one owned development (the text path's usual case): the app assigns it and any end marker completes it
            owned_source=development_ids[0] if len(development_ids) == 1 else None)
        records = []
        for line in parsed.get("lines", []):
            values = line.get("integrated_direction") or {}
            # A name column naming another speaker than the row's: ownership is ambiguous, so the record is rejected
            # (the manifest records the rejected speaker) and its siblings stay.
            speaker = None if line.get("speaker_label_conflict") else line["character_id"]
            records.append({"speaker": speaker, "text": line["text"],
                            field: values.get(field), **({"base": values.get("base")} if tags_job else {}),
                            "rate": values.get("rate"),
                            "gap": values.get("gap"), "direction": values.get("direction"),
                            "cue": values.get("cue"), "source": line.get("development_id") or next(iter(development_ids), ""),
                            "source_complete": line.get("source_complete", False)})
        return records

    nullable = {"type": ["string", "null"]}
    line_schema = deps.strict_object({
        "speaker": {"type": "string", "enum": sorted(set(cast_alias_by_id.values()))},
        "text": {"type": "string"}, **{key: nullable for key in fields}, "rate": nullable, "gap": nullable,
        "direction": nullable, "cue": nullable,
    })
    # The sent schema is the same for every packet of the job (job-wide speakers, no development IDs) so a provider's
    # prompt cache survives; this packet's IDs are enforced per record by the extractor and the owner aliases.
    tags_only, sent_schema = _tags_contract_options(tags_job, request.simultaneous_cues, line_schema)
    response_schema = deps.dialogue_developments_schema(sent_schema)
    if single_stage:  # the title, cast introductions and outline come first; the extractor reads the developments
        aliases = sorted(set(cast_alias_by_id.values()))
        response_schema = single_stage_schema(response_schema, aliases)
        tags_only = {**tags_only, **{key: single_stage_schema(tags_only[key], aliases) for key in (
            "strict_response_schema_override", "optional_response_schema_override") if key in tags_only}}
    validation_schema = {**sent_schema, "properties": {
        **line_schema["properties"], "source": {"type": "string", "enum": development_ids},
        "source_complete": {"type": "boolean"},
    }}
    contract = deps.LlmRecordContract("draft-dialogue", 2, validation_schema,
        "source", frozenset(development_ids), legacy_suffix="既定の一発話一行形式で返す。",
        legacy_parser=legacy_dialogue, merge_by_owner=False,
        loop_source=lambda content: _loop_text(content, development_ids),
        response_schema_override=response_schema, prompt_cache=not single_stage,
        record_extractor=lambda content: deps.extract_required_sources(content, development_ids), **tags_only)

    return contract


def _loop_text(content: str, development_ids: list[str]) -> str:
    """Every streamed line as `speaker|text`, repetitions included, so a loop of two casts trading the same lines is
    visible to the loop detector."""
    rows, _ = extract_source_lines(content, development_ids)
    return "\n".join(f"{row['speaker']}|{row['text']}" for row in rows if row.get("speaker") and row.get("text"))


def _progress_text(rows: list[dict[str, Any]], fields: list[str]) -> str:
    """The streamed records as the one-line-per-utterance text shown while a job runs."""
    return "\n".join(
        f"{row.get('cue') or 'NORMAL'}|{row['speaker']}|{row['text']}||" + "|".join(
            f"{key}={row[key]}" for key in (*fields, "rate", "gap", "direction") if row.get(key) is not None
        ) for row in rows if row.get("speaker") and row.get("text")
    )


def _record_integration_mode(
    request: deps.DraftRequest, job_id: str | None, parsed: dict[str, Any], cast_alias_by_id: dict[str, str],
) -> None:
    """The first response decides whether a job keeps integrated direction or falls back to the legacy pass."""
    cast_id_by_alias = {alias: cast_id for cast_id, alias in cast_alias_by_id.items()}
    valid_fields = sum(
        deps.usable_integrated_field_count(
            request,
            {**line, "character_id": cast_id_by_alias.get(str(line.get("character_id", "")), "")},
        )
        for line in parsed.get("lines", [])
    )
    if job_id:
        with deps.DRAFT_JOBS_LOCK:
            job = deps.DRAFT_JOBS.get(job_id)
            if isinstance(job, dict) and "integratedDirectionMode" not in job:
                job["integratedDirectionMode"] = "integrated" if valid_fields else "legacy"
                job["integratedDirectionFallbackReason"] = (
                    "" if valid_fields else "first response contained no direction fields"
                )


def dialogue_finish_reason(transport: Any) -> str | None:
    """How the call ended. A stream the app stopped on purpose (a whitespace run or a repeated phrase) never sees the
    provider's final event, so its transport reports missing_terminal_event; it is a degeneration stop, not an
    interrupted connection, and must not be reported as stream_interrupted."""
    return "degeneration_stop" if "degeneration_stop" in transport.warnings else transport.finish_reason


def generate_draft_dialogue(
    request: deps.DraftRequest,
    *,
    cast_context: list[dict[str, Any]],
    plan: dict[str, Any],
    chapter: dict[str, Any] | list[dict[str, Any]],
    chapter_index: int,
    requested_characters: int,
    remaining_characters: int,
    accepted_dialogue: dict[str, Any],
    continuity_state: str,
    completion_ledger: dict[str, Any] | None = None,
    token_budget: int,
    cast_alias_by_id: dict[str, str],
    debug_response_path: Path | None = None,
    on_progress: Callable[[str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    job_id: str | None = None,
    benchmark_seed: int | None = None,
    source_targets: dict[str, int] | None = None,
    single_stage: bool = False,
    copy_notice: bool = False,
) -> tuple[dict[str, Any], str | None]:
    expression = dialogue_expression(request, cast_alias_by_id)
    tags_job, fields = expression.tags_job, _line_fields(expression)
    packet_chapters = _as_packet_chapters(chapter)
    system = dialogue_system_prompt(request, expression, schema=_schema_stream_enabled(request), single_stage=single_stage)
    if deps.uses_shared_job_block(request):
        system = deps.draft_shared_job_block(request, cast_context) + system
    header_tokens = single_stage_header_tokens(len(cast_alias_by_id)) if single_stage else 0

    def build_user(history_start: int, compacted: int) -> dict[str, Any]:
        return dialogue_user_message(
            request, expression, cast_context=cast_context, plan=plan, packet_chapters=packet_chapters,
            requested_characters=requested_characters, remaining_characters=remaining_characters,
            accepted_dialogue=accepted_dialogue, continuity_state=continuity_state,
            completion_ledger=compact_ledger(completion_ledger, compacted),
            cast_alias_by_id=cast_alias_by_id, source_targets=source_targets, history_start=history_start,
            copy_notice=copy_notice,
            **({"assumed_line_characters": single_stage_line_characters(request.target_minutes)} if single_stage else {}))

    # A local model reads a bounded history window, whatever its context (draft_history_fit.window_start); a cloud
    # model keeps the whole history, which its prompt cache reuses.
    user, _ = fit_history(system, build_user, accepted_dialogue.get("lines", []), list(source_targets or {}),
                          requested_characters, header_tokens,
                          len((completion_ledger or {}).get("completed_sources", [])),
                          window=runs_locally(request.provider, request.model))
    wanted_characters = requested_characters
    development_ids, requested_characters, output_tokens = fit_dialogue_request(
        request, system, user, requested_characters, token_budget,
        extra_output_tokens=header_tokens,
        maximum_ratio=SINGLE_STAGE_MAXIMUM_RATIO if single_stage else None)
    # A piece the context made smaller is not meant to finish its scene, so it is not told to.
    if uses_scene_length_rule(request) and not single_stage and requested_characters >= wanted_characters:
        add_scene_length_rule(user, accepted_dialogue.get("lines", []))
    contract = _dialogue_contract(
        request, expression, cast_alias_by_id=cast_alias_by_id, cast_context=cast_context,
        development_ids=development_ids, single_stage=single_stage)
    loop_reason: str | None = None
    streamed_prefix = received = ""

    def retain_progress(content: str) -> None:
        nonlocal streamed_prefix
        streamed_prefix = content
        if on_progress:
            on_progress(content)

    def receive(content: str) -> None:
        nonlocal received
        received = content  # the raw text so far; a stop reads its records again from it
        retain_progress(content)

    streamed_records = []

    def retain_records(records):
        streamed_records.extend(records)
        retain_progress(_progress_text(streamed_records, fields))

    parsed: dict[str, Any] | None = None
    looped = False
    try:
        response = deps.complete_records(
            request,
            contract=contract,
            system=system,
            user=user,
            max_tokens=output_tokens,
            stream=True,
            temperature=0.8,
            debug_response_path=debug_response_path,
            on_records=retain_records,
            on_progress=receive,
            should_cancel=should_cancel,
            job_id=job_id,
            benchmark_seed=benchmark_seed,
            loop_detector=deps.draft_dialogue_loop_reason,
        )
        content = _progress_text(response.records, fields)
        raw_text = response.raw_response
        parsed = _schema_dialogue(response.records, tags=tags_job)
        parsed["_contract_mode"] = response.mode
        parsed["_partial"] = bool(response.transport.partial)
        parsed["_manifest"] = list(response.manifest)
        parsed["_finish_reason"] = dialogue_finish_reason(response.transport)
        parsed["_provider_output_tokens"] = response.transport.usage.get("completionTokens")
    except deps.DraftStreamLoopError as error:
        content, raw_text = error.content, received or error.content
        loop_reason = str(error)
        looped = True
    except deps.GenerationCancelled:
        raise
    except Exception as error:
        if not streamed_prefix:
            raise
        content, raw_text = streamed_prefix, received or streamed_prefix
        loop_reason = f"stream interrupted: {type(error).__name__}"
    if parsed is None:
        records = stopped_stream_records(
            contract, received=received, published=streamed_records, content=content, looped=looped)
        parsed = _schema_dialogue(tuple(records), tags=tags_job)
        parsed["_contract_mode"] = "schema" if streamed_records else "legacy"
        parsed["_partial"] = bool(loop_reason)
        parsed["_manifest"] = []
    finish_tag_lines(parsed, raw_text, request.expression_control)
    if single_stage:
        parsed["_single_stage_header"] = single_stage_header(raw_text, set(cast_alias_by_id.values()))
    parsed["_requested_sources"] = development_ids
    parsed["_requested_characters"] = requested_characters
    parsed["_context_capped"] = bool((deps.active_draft_capability_profile() or {}).get("contextCapped"))
    _record_integration_mode(request, job_id, parsed, cast_alias_by_id)
    return parsed, loop_reason


def normalize_draft_dialogue(
    raw: dict[str, Any],
    *,
    permitted: set[str],
    character_name_to_id: dict[str, str],
    chapter_index: int,
    line_offset: int = 0,
) -> dict[str, Any]:
    """Validate speaker IDs and establish globally unique immutable line IDs."""
    lines: list[dict[str, Any]] = []
    for number, raw_line in enumerate(raw.get("lines", []), start=1):
        if not isinstance(raw_line, dict):
            continue
        character_id = str(raw_line.get("character_id", "")).strip()
        character_id = character_name_to_id.get(character_id, character_id)
        # A line break inside the spoken text (often the two characters "\n") is joined (LLM output acceptance).
        text = join_text_breaks(strip_tag_markup(deps.strip_draft_emojis(str(raw_line.get("text", ""))))).strip()
        if character_id not in permitted or not text:
            continue
        normalized = {
                "line_id": f"C{chapter_index + 1:03d}L{line_offset + number:03d}",
                "character_id": character_id,
            "text": text,
        }
        if str(raw_line.get("development_id", "")).strip():
            normalized["development_id"] = str(raw_line["development_id"]).strip()
        if raw_line.get("source_complete") is True:
            normalized["source_complete"] = True
        values = raw_line.get("integrated_direction")
        if isinstance(values, dict) and values:
            normalized["integrated_direction"] = dict(values)
            # Anchors are matched against the cleaned body, so the reference text loses the same v5 markup.
            normalized["integrated_direction_source_text"] = join_text_breaks(strip_tag_markup(str(
                raw_line.get("integrated_direction_source_text", text)
            ))).strip()
        if raw_line.get("integrated_tags_cut") is True:
            normalized["integrated_tags_cut"] = True
        if raw_line.get("integrated_direction_attempted") is True:
            normalized["integrated_direction_attempted"] = True
            normalized["integrated_direction_origin"] = str(raw_line.get("integrated_direction_origin", ""))
            normalized["integrated_direction_next_origin"] = str(raw_line.get("integrated_direction_next_origin", ""))
        lines.append(normalized)
    return {"title": str(raw.get("title", "Scene")).strip() or "Scene", "lines": lines}


deps.register(
    __name__,
    [
        "generate_draft_dialogue",
        "normalize_draft_dialogue",
    ],
)
