from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from server.modules.script_assistant_plan_helpers import (
    _compact_plan_rows, continuation_tail, _fit_rewrite_plan_user, _normalize_proposal_cues, _original_target_context, shared_group_context,
)
from server.modules.script_assistant_apply import apply_script_assistant_proposal
from server.modules.script_assistant_cast_composition import (
    cast_composition_changes, cast_composition_original, cast_composition_warnings, restore_cast_composition_emojis, restore_paraphrase_emojis,
    rewrite_original,
)
from server.modules.script_assistant_placeholders import strip_stray_placeholders
from server.modules.script_assistant_cast_generation import generate_cast_composition_rows
from server.modules.script_assistant_tags import (
    body_text, forget_finish_reason, row_base_delivery, free_tag_count, free_tag_rows, editable_direction, has_spoken_text, is_tags_job, parse_assistant_lines, spoken_length,
)
from server.modules.llm_tag_policy import TagReport
from server.modules.script_assistant_intent import _minimum_simultaneous_lines, _simultaneous_requirement
from server.modules.script_assistant_prompt import (
    SCRIPT_ASSISTANT_SHARED_SYSTEM, _author_instruction, _system_prompt, rewrite_plan_instructions, with_task,
)
from server.modules.script_assistant_fitting import context_limit, fits, line_output_reservation
from server.modules.script_assistant_context_packing import explicit_reference_ids, pack_script_assistant_context
from server.modules.script_assistant_summary import summarize_rewrite_target
from server.modules.llm_transport import failure_reason
from server.registry import deps
from server.modules.job_publication import public_job

__all__ = ["apply_script_assistant_proposal"]
LOGGER = logging.getLogger(__name__)
def _alias(index: int) -> str:
    value = ""
    while True:
        value = chr(65 + index % 26) + value
        index = index // 26 - 1
        if index < 0:
            return value
def public_script_assistant_job(job: dict[str, Any]) -> dict[str, Any]:
    return public_job(job, {"request", "sourceProject", "expressionControl"})
def active_script_assistant_job() -> bool:
    with deps.SCRIPT_ASSISTANT_JOBS_LOCK:
        return any(job.get("status") in {"planning", "generating"} for job in deps.SCRIPT_ASSISTANT_JOBS.values())
def _update(job_id: str, **patch: Any) -> None:
    public = None
    with deps.SCRIPT_ASSISTANT_JOBS_LOCK:
        if job_id in deps.SCRIPT_ASSISTANT_JOBS:
            deps.SCRIPT_ASSISTANT_JOBS[job_id].update(patch)
            if patch.get("status") in {"completed", "failed", "cancelled"}:
                deps.finish_llm_operation(job_id, patch["status"])
            public = public_script_assistant_job(deps.SCRIPT_ASSISTANT_JOBS[job_id])
    if public is not None:
        deps.PROGRESS_EVENTS.observe(public)
def _cancelled(job_id: str) -> bool:
    with deps.SCRIPT_ASSISTANT_JOBS_LOCK:
        return bool(deps.SCRIPT_ASSISTANT_JOBS.get(job_id, {}).get("cancelRequested"))
def _call(request: Any, job_id: str, *, system: str, user: dict[str, Any], max_tokens: int,
          temperature: float, path: Path, feature: str) -> str:
    if _cancelled(job_id):
        raise deps.GenerationCancelled("AI台本編集をキャンセルしました。")
    forget_finish_reason()
    return deps.complete_text(
        request, contract=deps.TEXT_CONTRACTS[feature], system=system, user=user,
        max_tokens=max_tokens, temperature=temperature,
        debug_response_path=path, should_cancel=lambda: _cancelled(job_id), job_id=job_id, feature=feature,
    )
def _cast_payload(
    project: dict[str, Any], request: Any, reference_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    included = {*request.character_ids, *(reference_ids or set())}
    characters = [item for item in project.get("characters", []) if str(item.get("id", "")) in included]
    aliases = {str(character.get("id", "")): _alias(index) for index, character in enumerate(characters)}
    contexts = project.get("scriptCastContexts", {})
    compiled, _audit = deps.compile_cast_context(
        request, characters, project_id=str(project.get("id", "default")), aliases=aliases,
    )
    payload = []
    for item, character in zip(deps.draft_dialogue_cast_context(compiled), characters):
        character_id = str(character.get("id", ""))
        candidate = character_id in request.character_ids
        item = {**item, "alias": item.pop("cast", aliases[character_id]),
                "script_context": contexts.get(character_id),
                "generation_candidate": candidate}
        if candidate:
            item["profile_details"] = item.get("exact_profile", {})
        else:
            item.pop("exact_profile", None)
            item.pop("summary", None)
            item.pop("relations", None)
            item.pop("preferences", None)
        payload.append(item)
    return payload, aliases
def _cast_subset(cast: list[dict[str, Any]], aliases: dict[str, str], character_ids: set[str]) -> list[dict[str, Any]]:
    wanted_aliases = {aliases[item] for item in character_ids if item in aliases}
    return [item for item in cast if str(item.get("alias", "")) in wanted_aliases]
def _dialogue_call(request: Any, job_id: str, *, system: str, user: dict[str, Any], max_tokens: int,
                   temperature: float, path: Path, existing_rows: list[dict[str, Any]]) -> tuple[str, str]:
    try:
        return _call(
            request, job_id, system=system, user=user, max_tokens=max_tokens, temperature=temperature,
            path=path, feature="script-assistant-dialogue",
        ), ""
    except deps.GenerationCancelled:
        raise
    except Exception as error:
        if existing_rows:
            return "", f"後続区間を生成できなかったため部分提案です{_partial_reason(error)}"
        raise
def _partial_reason(error: Exception) -> str:
    """The Japanese category of a failed call for a partial-proposal warning; a raw provider message stays in the log."""
    LOGGER.warning("script assistant call failed: %s: %s", type(error).__name__, failure_reason(str(error)))
    return f": {error}" if isinstance(error, deps.TransportFailure) else ""


def _dialogue_temperature(operation: str) -> float:
    return {"cast-compose": 0.35, "paraphrase": 0.55, "rewrite": 0.8}.get(operation, 0.7)


def _required_simultaneous(request, required):
    return _simultaneous_requirement(request) if required else ""


def _rewrite_plan(request: Any, job_id: str, project: dict[str, Any], group: dict[str, Any],
                  context: dict[str, Any], shared: dict[str, Any], debug: Path,
                  group_index: int, group_total: int, simultaneous_requirement: str) -> str:
    _update(
        job_id, status="planning", phase="rewrite-plan",
        message=f"{group_index}/{group_total} シーンの書き直し方針を組み立てています…",
        overallProgress=min(30, 10 + 20 * group_index / group_total),
    )
    system = SCRIPT_ASSISTANT_SHARED_SYSTEM
    original_rows = _compact_plan_rows(context["selected"])
    target_summaries = summarize_rewrite_target(
        request, job_id, str(project.get("id", "")), str(group["id"]), context["selected"], debug, call=_call,
    )
    if target_summaries:
        original_rows = []
    plan_user = _fit_rewrite_plan_user(system, with_task(dict(shared), rewrite_plan_instructions(simultaneous_requirement), {
            "author_instruction": request.instruction.strip() or "指定なし",
            "original_target_rows": original_rows,
            **({"target_segment_summaries": target_summaries} if target_summaries else {}),
            "fixed_replacement_count": len(group["originalLines"]) if group["fixed"] else None,
            "target_line_count": group.get("targetLineCount"),
            "target_spoken_characters": group.get("targetCharacters"),
        }))
    minimum_plan_output = 256
    if not fits(system, plan_user, minimum_plan_output):
        input_tokens = deps.estimate_llm_input_tokens(system, plan_user)
        safety = deps.DRAFT_CONTEXT_SAFETY_MARGIN
        required = input_tokens + minimum_plan_output + safety
        raise RuntimeError(
            "書き直し方針の必須ContextがモデルのContext上限へ収まりません"
            f"（入力約{input_tokens}、最小出力予約{minimum_plan_output}、安全余白{safety}、"
            f"必要約{required}、上限{context_limit()}トークン）。")
    raw = _call(
        request, job_id, system=system, user=plan_user, max_tokens=1400, temperature=0.35,
        path=debug / f"group-{group_index}-rewrite-plan.txt", feature="script-assistant-rewrite-plan",
    ).strip()
    if not raw:
        raise RuntimeError("LLMから利用できる書き直し方針を取得できませんでした。")
    return raw


def _owned_text(
    request: Any, raw: dict[str, Any], raw_text: str, text: str, index: int, parsed: list[dict[str, Any]], original: list[dict[str, Any]],
    requested: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], str] | None:
    """The source line a paraphrase or cast-composition record replaces and its body with the author's emoji or markup restored."""
    if request.operation == "paraphrase":
        source = rewrite_original(raw, original, index=index, parsed=parsed, requested=requested)
        if source is None:
            return None
        restored = restore_paraphrase_emojis(text, str(source.get("text", "")))
        return (source, restored) if restored and deps.strip_draft_emojis(restored).strip() else None  # a lone placeholder says nothing
    source = cast_composition_original(raw, index, len(parsed), original)
    if source is None:
        return None
    tags_job = is_tags_job(request)
    restored = restore_cast_composition_emojis(raw_text, str(source.get("text", "")), tags=tags_job)
    if restored is None or (tags_job and not has_spoken_text(restored)):
        return None  # the author's markup cannot be kept
    return source, restored


def _direct_rows(
    request: Any, parsed: list[dict[str, Any]], original: list[dict[str, Any]], requested: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """`requested`: the source rows this call asked a paraphrase for (all of `original` when omitted)."""
    records = [(row, dict(row.get("integrated_direction", {}))) for row in parsed]
    values = deps.normalize_negative_gap_ownership(records, default_gap=request.line_gap)
    policy = deps.performance_direction_policy(request)
    tags_job = is_tags_job(request)
    rows: list[dict[str, Any]] = []
    for index, (raw, direction) in enumerate(zip(parsed, values, strict=True)):
        raw_text = str(raw.get("text", ""))
        text = body_text(request, raw_text)
        if not text:
            continue
        source = None
        if request.operation in {"cast-compose", "paraphrase"}:
            owned = _owned_text(request, raw, raw_text, text, index, parsed, original, requested)
            if owned is None:
                continue  # no clear owner, or no usable text: the line stays as it is
            source, text = owned
        character_id = str(raw.get("character_id", ""))
        if request.operation == "paraphrase" and source is not None:
            character_id = str(source.get("characterId", ""))
        elif source is not None:
            character_id = str(source.get("characterId", ""))
        report = TagReport()
        direction = editable_direction(request, direction)
        patch = deps.apply_performance_direction(
            policy, {"text": text, "baseDelivery": source.get("baseDelivery") if source is not None else None}, direction, character_id=character_id,
            tag_report=report, tags_complete=not raw.get("integrated_tags_cut"),
        )
        intent_direction = str(source.get("stageDirection", "")) if source is not None else str(patch.get("stageDirection", ""))
        directed = deps.enforce_tutting_intent(str(patch.get("text", text)), intent_direction)
        author_text = str(source.get("text", "")) if source is not None else "\n".join(str(item.get("text", "")) for item in original)
        directed = strip_stray_placeholders(directed, author_text)  # never shown or stored
        row = {
            "id": deps.new_id("assistant_row"), "characterId": character_id, "text": directed,
            "stageDirection": str(patch.get("stageDirection", "")),
            "speechRate": patch.get("speechRate", request.speech_rate),
            "gapSeconds": patch.get("gapSeconds", request.line_gap),
            "cueMarker": str(patch.get("simultaneous_marker", "")),
        }
        if tags_job:
            row["freeTags"] = free_tag_rows(report)  # a proposal only: applying the row never stores it
        if source is not None:
            row.update({
                "originalLineId": str(source.get("id", "")),
                "stageDirection": str(source.get("stageDirection", "")),
                "speechRate": source.get("speechRate"), "gapSeconds": source.get("gapSeconds"),
            })
        row.update(row_base_delivery(patch, source))
        rows.append(row)
    if request.operation != "paraphrase":
        return rows
    # A model can repeat or reorder independently addressable rewrite records.
    # Keep the first usable record for each source row, then restore project
    # order so a malformed sibling cannot change row ownership in the preview.
    order = {str(row.get("id", "")): index for index, row in enumerate(original)}
    unique: dict[str, dict[str, Any]] = {}
    for row in rows:
        source_id = str(row.get("originalLineId", ""))
        if source_id in order and source_id not in unique:
            unique[source_id] = row
    return sorted(unique.values(), key=lambda row: order[str(row["originalLineId"])])


def _proposal_group(
    request: Any, project: dict[str, Any], group: dict[str, Any], rows: list[dict[str, Any]],
    reviewed_count: int, target_lines: int, target_characters: int, simultaneous_requirement: str,
) -> dict[str, Any]:
    if not rows and not (request.operation == "cast-compose" and reviewed_count):
        raise RuntimeError("LLMから利用できる発話行を取得できませんでした。")
    if request.operation == "paraphrase":
        # Each row keeps the source line its rewrite id named; rows arrive across retries in any order.
        order = {str(line.get("id", "")): index for index, line in enumerate(group["originalLines"])}
        rows.sort(key=lambda row: order.get(str(row.get("originalLineId", "")), len(order)))
    elif request.operation != "cast-compose" and (group["fixed"] or len(rows) == len(group["originalLines"])):
        for row, original in zip(rows, group["originalLines"], strict=False):  # rows without an owner: by position
            row["originalLineId"] = str(original.get("id", ""))
    cue_allowed = request.operation in {"insert", "rewrite"} and group["contiguous"] and request.simultaneous_cues
    _normalize_proposal_cues(rows, allowed=cue_allowed)
    atomic = request.operation == "rewrite" and group["contiguous"] and len(rows) != len(group["originalLines"])
    warnings = cast_composition_warnings(request.operation, reviewed_count, target_lines, bool(rows))
    if simultaneous_requirement and not any(row.get("proposalCueId") for row in rows):
        warnings.append("指定された同時発話を提案内に構成できませんでした。この提案は同時発話の要望を満たしていません。")
    if target_lines and request.operation != "cast-compose" and len(rows) < target_lines:
        warnings.append(f"目標{target_lines}行のうち{len(rows)}行を提案しました。")
    if target_characters and sum(spoken_length(request, row["text"]) for row in rows) < target_characters:
        warnings.append("指定した分量より短い部分提案です。")
    names = {str(item.get("id", "")): str(item.get("name", "")) for item in project.get("characters", [])}
    for row in rows:
        row["characterName"] = names.get(row["characterId"], "")
    return {
        "id": group["id"], "sceneId": group["sceneId"], "sceneTitle": group["sceneTitle"],
        "atomic": atomic, "contiguous": group["contiguous"], "rows": rows,
        "originalRows": [{
            "id": line.get("id"), "characterId": line.get("characterId"),
            "characterName": names.get(str(line.get("characterId", "")), ""), "text": line.get("text", ""),
            "stageDirection": line.get("stageDirection", ""), "enabled": line.get("enabled", True),
            "hasTakes": bool(line.get("takes")),
        } for line in group["originalLines"]],
        "warnings": warnings, "insertIndex": group["insertIndex"], "targetLineIds": group["targetLineIds"],
    }


def _generate_group(request: Any, job_id: str, project: dict[str, Any], group: dict[str, Any],
                    context: dict[str, Any], debug: Path, group_index: int, group_total: int,
                    *, requires_simultaneous: bool) -> dict[str, Any]:
    context = pack_script_assistant_context(request, job_id, context, debug, call=_call)
    reference_ids = set(context["_reference_ids"])
    reference_ids.update(explicit_reference_ids(project, request.instruction))
    cast, aliases = _cast_payload(project, request, reference_ids)
    if request.operation in {"paraphrase", "cast-compose"}:
        speaking = {str(row.get("characterId", "")) for row in group["originalLines"]}
        cast = _cast_subset(cast, aliases, speaking | reference_ids)
    alias_to_id = {alias: character_id for character_id, alias in aliases.items()}
    summary = "\n".join(
        [*(item["summary"] for item in context["distant_context"]), context["middle_context"]]
    ).strip()
    simultaneous_requirement = _required_simultaneous(request, requires_simultaneous)
    shared = shared_group_context(cast, context, simultaneous_requirement)
    rewrite_plan = _rewrite_plan(
        request, job_id, project, group, context, shared, debug, group_index, group_total,
        simultaneous_requirement,
    ) if request.operation == "rewrite" else ""
    target_lines = int(group.get("targetLineCount", 0))
    if simultaneous_requirement and request.target_kind == "lines":
        target_lines = max(_minimum_simultaneous_lines(request), target_lines)
    target_characters = int(group.get("targetCharacters", 0))
    rows: list[dict[str, Any]] = []
    reviewed_count = 0
    generation_warning = ""
    if request.operation == "cast-compose":
        rows, reviewed_count, generation_warning = generate_cast_composition_rows(
            request, job_id, group, context, cast, alias_to_id, summary, debug, group_index, group_total,
            call=_call, update=_update, direct_rows=_direct_rows,
        )
        attempts = 0
    else:
        attempts = 0
    pending_fixed = list(group["originalLines"]) if request.operation == "paraphrase" else []
    names = {str(item.get("id", "")): str(item.get("name", "")) for item in project.get("characters", [])}
    instructions = _system_prompt(request, group, simultaneous_requirement)
    while request.operation != "cast-compose":
        remaining_lines = len(pending_fixed) if pending_fixed else max(0, target_lines - len(rows))
        remaining_characters = max(0, target_characters - sum(spoken_length(request, row["text"]) for row in rows))
        if (target_lines and remaining_lines == 0) or (target_characters and remaining_characters == 0):
            break
        requested = remaining_lines if target_lines else max(1, (remaining_characters + 54) // 55)
        attempts += 1
        _update(job_id, status="generating", phase="dialogue", message=f"{group_index}/{group_total} シーンの提案を生成しています…",
                overallProgress=min(90, 10 + 80 * ((group_index - 1) + min(1, len(rows) / max(1, target_lines))) / group_total))

        def build_generation_context(count: int) -> dict[str, Any]:
            selected = pending_fixed[:count] if pending_fixed else context["selected"]
            value = with_task(shared, instructions, {
                "author_instruction": _author_instruction(request), "requested_line_count": count,
                "target_spoken_characters_remaining": remaining_characters or None,
                "accepted_continuation_tail": continuation_tail(rows, names),
            }, key="task_instructions" if rewrite_plan else "dialogue_instructions")
            value.update(_original_target_context(request, selected, group["originalLines"]))
            if rewrite_plan:
                value["rewrite_plan"] = rewrite_plan
            return value

        system = SCRIPT_ASSISTANT_SHARED_SYSTEM
        while requested > 1 and not fits(system, build_generation_context(requested), line_output_reservation(requested)):
            requested = max(1, requested // 2)
        generation_context = build_generation_context(requested)
        if not fits(system, generation_context, line_output_reservation(requested)):
            raise RuntimeError("近接・人物・編集対象Contextと出力予約がモデルのContext上限へ収まりません。")
        raw, generation_warning = _dialogue_call(
            request, job_id, system=system, user=generation_context,
            max_tokens=line_output_reservation(requested), temperature=_dialogue_temperature(request.operation),
            path=debug / f"group-{group_index}-attempt-{attempts}.txt", existing_rows=rows,
        )
        parsed = parse_assistant_lines(
            request, raw, allowed_speakers=set(request.character_ids), speaker_aliases=alias_to_id, cast=cast,
            originals=group["originalLines"], request_names=[names.get(item, "") for item in request.character_ids],
        )
        accepted = _direct_rows(request, parsed, group["originalLines"], pending_fixed[:requested] if pending_fixed else None)
        if pending_fixed:
            processed_ids = {str(item.get("id", "")) for item in pending_fixed[:requested]}
            accepted = [row for row in accepted if str(row.get("originalLineId", "")) in processed_ids]
        if not accepted:
            break
        accepted, reviewed = cast_composition_changes(request.operation, accepted, group["originalLines"])
        reviewed_count += reviewed
        rows.extend(accepted[:remaining_lines] if target_lines else accepted)
        if pending_fixed:
            accepted_ids = {str(row.get("originalLineId", "")) for row in accepted}
            processed = pending_fixed[:requested]
            pending_fixed = pending_fixed[requested:]
            missing = [item for item in processed if str(item.get("id", "")) not in accepted_ids]
            pending_fixed.extend(missing)
            if missing and not accepted_ids:
                break
    proposal = _proposal_group(
        request, project, group, rows, reviewed_count, target_lines, target_characters, simultaneous_requirement,
    )
    if generation_warning:
        proposal["warnings"].append(generation_warning)
    return proposal


def run_script_assistant_job(job_id: str, request: Any, project: dict[str, Any]) -> None:
    debug = deps.draft_debug_directory(job_id)
    try:
        deps.activate_script_assistant_context(job_id, request)
        groups = deps.prepare_script_assistant_groups(project, request)
        simultaneous_requirement = _simultaneous_requirement(request)
        if simultaneous_requirement:
            if not request.simultaneous_cues:
                raise RuntimeError("同時発話の明示要望には「同時発話の提案を許可」が必要です。")
            if len(request.character_ids) < 2:
                raise RuntimeError("同時発話の明示要望には生成対象キャストが2人以上必要です。")
            if not any(group["contiguous"] for group in groups):
                raise RuntimeError("飛び飛びの行選択では同時発話を新しく構成できません。")
        simultaneous_group_index = next(
            (index for index, group in enumerate(groups, 1) if group["contiguous"]), None,
        ) if simultaneous_requirement else None
        signature = deps.script_assistant_signature(project, request)
        _update(job_id, phase="context", message="台本の文脈を整理しています…", overallProgress=5)
        proposals = []
        generation_warnings: list[str] = []
        for index, group in enumerate(groups, 1):
            if _cancelled(job_id):
                raise deps.GenerationCancelled("AI台本編集をキャンセルしました。")
            context = deps.script_assistant_context(project, group)
            try:
                proposals.append(_generate_group(
                    request, job_id, project, group, context, debug, index, len(groups),
                    requires_simultaneous=index == simultaneous_group_index,
                ))
            except deps.GenerationCancelled:
                raise
            except Exception as error:
                if not proposals:
                    raise
                generation_warnings.append(
                    f"{index}/{len(groups)} シーン目は提案を生成できませんでした{_partial_reason(error)}"
                )
                break
        if _cancelled(job_id):
            raise deps.GenerationCancelled("AI台本編集をキャンセルしました。")
        proposal_id = deps.new_id("assistant_proposal")
        proposal = {"id": proposal_id, "jobId": job_id, "createdAt": deps.now_ms(),
                    "sourceSignature": signature, "request": request.model_dump(), "groups": proposals}
        with deps.SCRIPT_ASSISTANT_JOBS_LOCK:
            deps.SCRIPT_ASSISTANT_PROPOSALS[proposal_id] = proposal
        warnings = [warning for group in proposals for warning in group["warnings"]] + generation_warnings
        message = "一部の提案を確認できます。" if generation_warnings else "提案を確認できます。"
        counters = {"freeTagCount": free_tag_count(proposals)} if is_tags_job(request) else {}
        _update(job_id, status="completed", phase="completed", message=message,
                overallProgress=100, proposalId=proposal_id, sourceSignature=signature, groups=proposals,
                warnings=warnings, completedAt=deps.now_ms(), **counters)
    except deps.GenerationCancelled:
        _update(job_id, status="cancelled", phase="cancelled", message="生成をキャンセルしました。台本は変更していません。",
                completedAt=deps.now_ms())
    except Exception as error:
        _update(job_id, status="failed", phase="failed", message=f"提案を生成できませんでした: {deps.user_facing_message(error)}",
                error=type(error).__name__, completedAt=deps.now_ms())
    finally:
        deps.clear_script_assistant_context()
deps.register(__name__, [
    "active_script_assistant_job", "public_script_assistant_job", "run_script_assistant_job",
])
