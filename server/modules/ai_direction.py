from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from server.modules.base_delivery import base_delivery_tag
from server.modules.direction_context import DIRECTION_CONTEXT_SIZE, direction_chunk_size
from server.modules.direction_fields import emoji_enabled_for_cast
from server.registry import deps
from server.modules.ai_direction_response import (  # noqa: F401
    _parse, _record_values, _direction_contract, _project_direction_records, _response_token_limit,
    _direction_number, _enforce_patch_tutting, _directed_emoji_text, _performance_patch, _request_response,
    _request_text,
)
from server.modules.ai_direction_prompt import active_tag_kinds
from server.modules.ai_direction_tags import tag_cast_context, tag_row_flags
from server.modules.llm_tag_policy import TagReport
from server.modules.tag_kinds import strip_markup_groups

def _spoken(project: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [
        (scene, line)
        for scene in project.get("scenes", [])
        if isinstance(scene, dict)
        for line in scene.get("lines", [])
        if isinstance(line, dict) and str(line.get("text", "")).strip() and str(line.get("characterId", "")).strip()
    ]
def _requires_llm(request: deps.AiDirectionRequest) -> bool:
    expression = (
        any((request.tag_expressions, request.sound_tags, request.scope_tags))
        if request.expression_control == "tags" else request.emoji_expressions
    )
    return any((expression, request.speech_rate, request.gap_seconds, request.stage_direction))
def _apply_removals(line: dict[str, Any], request: deps.AiDirectionRequest) -> bool:
    """Apply deterministic removals and report whether the audio itself changed."""
    render_changed = False
    tags_job = request.expression_control == "tags"
    removed_kinds = [
        group for group, flag in (
            ("expression", request.remove_tag_expressions), ("sound", request.remove_sound_tags),
            ("scope", request.remove_scope_tags),
        ) if flag
    ]
    if removed_kinds and tags_job:
        text = str(line.get("text", ""))
        if (without_tags := strip_markup_groups(text, removed_kinds)) != text:
            line["text"] = without_tags
            render_changed = True
    if request.remove_emoji_expressions and not tags_job:
        text = str(line.get("text", ""))
        without_expressions = deps.strip_irodori_expression_emojis(text)
        if without_expressions != text:
            line["text"] = without_expressions
            render_changed = True
    if request.remove_speech_rate:
        render_changed |= line.pop("speechRate", None) is not None
    if request.remove_gap_seconds:
        line.pop("gapSeconds", None)
    if request.remove_stage_direction:
        render_changed |= line.pop("stageDirection", None) is not None
    return render_changed


def _apply_base_delivery(line: dict[str, Any], update: dict[str, Any], overwrite: bool) -> bool:
    """Take the base delivery out of the update and store it; True when the line's stored base changed.

    A malformed stored base counts as unset (the same reading as the proposal's); [] is an explicit 指定なし.
    """
    if "baseDelivery" not in update:
        return False
    proposed = update.pop("baseDelivery")
    current = line.get("baseDelivery") if base_delivery_tag(line.get("baseDelivery")) else []
    if (current and not overwrite) or current == proposed:
        return False
    if proposed:
        line["baseDelivery"] = proposed
    else:  # an explicit "none": the line goes back to 指定なし
        line.pop("baseDelivery", None)
    return True


def _apply_updates(request: deps.AiDirectionRequest, updates: list[dict[str, Any]]) -> list[str]:
    with deps.PROJECT_ROOT_LOCK:
        return _apply_updates_locked(request, updates)


def _apply_updates_locked(request: deps.AiDirectionRequest, updates: list[dict[str, Any]]) -> list[str]:
    latest = deps.read_project()
    updates_by_id = {update["id"]: update for update in updates}
    render_line_ids: list[str] = []
    for scene in latest.get("scenes", []):
        for line in scene.get("lines", []):
            line.pop("takesNeedRegeneration", None)
            update = updates_by_id.get(str(line.get("id")))
            if not update:
                continue
            if not request.overwrite_existing:
                for key in ("speechRate", "gapSeconds", "stageDirection"):
                    if key in update and line.get(key) not in (None, ""):
                        update.pop(key)
            render_changed = any(
                line.get(key) != update[key] for key in ("text", "speechRate", "stageDirection") if key in update
            )
            render_changed |= _apply_base_delivery(line, update, request.overwrite_existing)
            line.update({key: value for key, value in update.items() if key != "id"})
            render_changed |= _apply_removals(line, request)
            if render_changed and line.get("takes"):
                render_line_ids.append(str(line.get("id")))
    deps.write_project(latest)
    return render_line_ids



def direct_performance_chunk(
    request: deps.AiDirectionRequest,
    *,
    job_id: str,
    chunk: list[dict[str, Any]],
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    cast_context: list[dict[str, Any]] | None = None,
    chunk_index: int,
    chunk_total: int,
    debug_directory: Path,
    completed_lines_before: int = 0,
    performance_total_lines: int | None = None,
    simultaneous_cues: bool = False, emoji_enabled_by_character: dict[str, bool] | None = None,
    tag_report: TagReport | None = None,
    tag_kinds: frozenset[str] | None = None, missing_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Accept every usable field from one directing response (`tag_kinds`: the job-wide tag kinds, see the prompt builder;
    `missing_ids` collects the lines the response left out)."""
    allowed = set(request.allowed_emojis).intersection(deps.AI_PROPOSABLE_EMOJIS)
    if deps.draft_cancel_requested(job_id):
        raise deps.GenerationCancelled("AI演出をキャンセルしました。")
    deps.update_draft_job(
        job_id,
        performanceAttempt=1,
        message="LLMの応答を待っています",
    )
    aliases = {str(row["alias"]) for row in chunk}

    def report_progress(streamed: str) -> None:
        parsed_lines = len(aliases.intersection(_parse(streamed)))
        patch = {"receivedCharacters": len(streamed), "receivedRecords": parsed_lines}
        if performance_total_lines:
            completed = completed_lines_before + parsed_lines
            patch.update(
                performanceCompletedLines=completed,
                performanceTotalLines=performance_total_lines,
                message="演技設定を受信しています",
            )
            deps.advance_draft_progress(
                job_id,
                overall_progress=deps.draft_performance_overall_progress(completed, performance_total_lines),
            )
        deps.update_draft_job(job_id, **patch)

    content, cut_alias = _request_response(
        request,
        chunk,
        before,
        after,
        cast_context,
        job_id=job_id,
        debug_response_path=debug_directory / f"direction-chunk-{chunk_index:02d}-attempt-1.txt",
        on_progress=report_progress,
        simultaneous_cues=simultaneous_cues,
        tag_kinds=tag_kinds,
    )
    parsed = _parse(content)
    deps.update_draft_job(job_id, receivedCharacters=len(content), receivedRecords=len(parsed))
    if missing_ids is not None:
        missing_ids.extend(str(row["id"]) for row in chunk if row["alias"] not in parsed)
    updates = []
    values_by_row = deps.normalize_negative_gap_ownership(
        [(row, _record_values(parsed.get(row["alias"], []), tags=request.expression_control == "tags")) for row in chunk],
        default_gap=0.7, following_row=after[0] if after else None,
    )
    for row, values in zip(chunk, values_by_row, strict=True):
        if emoji_enabled_by_character is not None and not emoji_enabled_by_character.get(str(row.get("character_id", "")), False):
            values.pop("emoji", None)
        updates.append({"id": row["id"], **_performance_patch(
            request, row, values, allowed, tag_report=tag_report, tags_complete=row["alias"] != cut_alias)})
    if simultaneous_cues and aliases.issubset(parsed):
        for update, row in zip(updates, chunk, strict=True):
            cue = _record_values(parsed.get(row["alias"], []), tags=request.expression_control == "tags").get("cue", "").strip()
            if deps.CUE_MARKER.fullmatch(cue):
                update["simultaneous_marker"] = cue
    return updates



@dataclass
class _DirectionRun:
    """What a direction job has done so far; the failure report and the partial apply read it."""

    stage: str = "対象行の確認"
    completed_chunks: int = 0
    all_updates: list[dict[str, Any]] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    tag_report: TagReport = field(default_factory=TagReport)
    missing_ids: list[str] = field(default_factory=list)  # requested lines the model returned no record for

    @property
    def directed_lines(self) -> int:
        return len(self.all_updates) - len(self.missing_ids)


@dataclass(frozen=True)
class _DirectionTargets:
    spoken: list[tuple[dict[str, Any], dict[str, Any]]]
    first: int
    rows: list[dict[str, Any]]
    cast_context: list[dict[str, Any]]
    characters: dict[str, str]

    def context(self, index: int) -> dict[str, Any] | None:
        """The spoken line at `index` as context for a neighbouring chunk; None outside the script."""
        spoken, first, rows, characters = self.spoken, self.first, self.rows, self.characters
        if not 0 <= index < len(spoken):
            return None
        if first <= index < first + len(rows):
            return {**rows[index - first], "alias": "C"}
        _, line = spoken[index]
        return {
            "alias": "C",
            "character_id": str(line.get("characterId", "")),
            "name": characters.get(str(line.get("characterId")), "?"),
            "text": str(line.get("text", "")),
            "rate": line.get("speechRate", "未設定"),
            "gap": line.get("gapSeconds", "未設定"),
            "stage": str(line.get("stageDirection", "")),
        }

    def neighbours(self, start: int, stop: int) -> list[dict[str, Any]]:
        return [item for index in range(start, stop) if (item := self.context(index))]


def _direction_targets(project: dict[str, Any], request: deps.AiDirectionRequest) -> _DirectionTargets:
    """The selected lines as prompt rows plus the cast around them; rejects an invalid or non-contiguous selection."""
    spoken = _spoken(project)
    by_id = {str(line["id"]): (scene, line) for scene, line in spoken}
    if len(set(request.line_ids)) != len(request.line_ids) or any(item not in by_id for item in request.line_ids):
        raise RuntimeError("対象行が無効です。台本を開き直して選び直してください。")
    ordered = [item for item in spoken if str(item[1]["id"]) in set(request.line_ids)]
    positions = [index for index, (_, line) in enumerate(spoken) if str(line["id"]) in set(request.line_ids)]
    if positions != list(range(min(positions), max(positions) + 1)):
        raise RuntimeError("対象行は有効発話行の連続範囲で指定してください。")
    characters = {str(item.get("id")): str(item.get("name", "")) for item in project.get("characters", [])}
    adjacent = spoken[max(0, min(positions) - DIRECTION_CONTEXT_SIZE):max(positions) + DIRECTION_CONTEXT_SIZE + 1]
    character_ids = list(dict.fromkeys(str(line.get("characterId")) for _, line in [*ordered, *adjacent]))
    selected_characters = [item for item in project.get("characters", []) if str(item.get("id")) in character_ids]
    cast_alias_by_id = {character_id: chr(65 + index) for index, character_id in enumerate(character_ids)}
    cast_context = deps.draft_cast_context(selected_characters, cast_alias_by_id=cast_alias_by_id)
    if request.expression_control == "tags":
        cast_context = tag_cast_context(request, cast_context, cast_alias_by_id)
    rows = [
        {
            "alias": f"L{i}",
            "id": str(line["id"]),
            "character_id": str(line.get("characterId", "")),
            **(
                {**tag_row_flags(request, str(line.get("characterId", ""))),
                 "baseDelivery": line.get("baseDelivery")}
                if request.expression_control == "tags"
                else {"emoji_allowed": request.emoji_expressions and emoji_enabled_for_cast(request, str(line.get("characterId", "")))}
            ),
            "name": characters.get(str(line.get("characterId")), "?"),
            "text": str(line.get("text", "")),
            "rate": line.get("speechRate", "未設定"),
            "gap": line.get("gapSeconds", "未設定"),
            "stage": str(line.get("stageDirection", "")),
        }
        for i, (_, line) in enumerate(ordered, 1)
    ]
    return _DirectionTargets(spoken, min(positions), rows, cast_context, characters)


def _fit_chunk(
    targets: _DirectionTargets, cursor: int, maximum_chunk: int, profile: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """The largest chunk (with its neighbours) whose estimated request fits the model context."""
    rows = targets.rows
    chunk_start = targets.first + cursor
    sizes = (*reversed(deps.DIRECTION_CHUNK_CANDIDATES), 5, 1)
    for size in dict.fromkeys(size for size in (maximum_chunk, *sizes) if size <= maximum_chunk):
        candidate = rows[cursor : cursor + size]
        before = targets.neighbours(chunk_start - DIRECTION_CONTEXT_SIZE, chunk_start)
        after_start = chunk_start + len(candidate)
        after = targets.neighbours(after_start, after_start + DIRECTION_CONTEXT_SIZE)
        output_tokens = _response_token_limit(candidate)
        input_tokens = deps.direction_input_token_estimate(candidate, before, after, targets.cast_context)
        context_limit = deps.select_direction_context(
            profile,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        if context_limit is not None or profile.get("contextCeiling") is None:
            profile["directionChunkSize"] = len(candidate)
            profile["chunkShrinkReason"] = (
                f"推定要求が上限を超えるため{maximum_chunk}行から{len(candidate)}行へ縮小"
                if len(candidate) < maximum_chunk
                else ""
            )
            return candidate, before, after
    raise RuntimeError("1行のAI演出プロンプトも利用可能なContextへ収まりません。")


def _remember_chunk_updates(chunk: list[dict[str, Any]], updates: list[dict[str, Any]]) -> None:
    """Later chunks see the accepted direction of earlier ones as context."""
    for row, update in zip(chunk, updates, strict=True):
        if "text" in update:
            row["text"] = update["text"]
        if "speechRate" in update:
            row["rate"] = update["speechRate"]
        if "gapSeconds" in update:
            row["gap"] = update["gapSeconds"]
        if "stageDirection" in update:
            row["stage"] = update["stageDirection"]


def _direct_chunks(
    job_id: str, request: deps.AiDirectionRequest, run: _DirectionRun, targets: _DirectionTargets,
    profile: dict[str, Any], debug_directory: Path, job_tag_kinds: Any,
) -> None:
    rows = run.rows
    maximum_chunk = direction_chunk_size(profile)
    cursor = 0
    chunk_index = 0
    while cursor < len(rows):
        chunk_index += 1
        chunk, before, after = _fit_chunk(targets, cursor, maximum_chunk, profile)
        remaining = len(rows) - cursor
        chunk_total = chunk_index + max(0, (remaining - len(chunk) + maximum_chunk - 1) // maximum_chunk)
        run.stage = f"AI演出チャンク {chunk_index}/{chunk_total}"
        deps.write_draft_debug_response(
            debug_directory / f"direction-chunk-{chunk_index:02d}-profile.json",
            json.dumps(profile, ensure_ascii=False, indent=2),
        )
        try:
            updates = direct_performance_chunk(
                request,
                job_id=job_id,
                chunk=chunk,
                before=before,
                after=after,
                cast_context=targets.cast_context,
                chunk_index=chunk_index,
                chunk_total=chunk_total,
                debug_directory=debug_directory,
                completed_lines_before=run.directed_lines,
                performance_total_lines=len(rows),
                tag_report=run.tag_report,
                tag_kinds=job_tag_kinds,
                missing_ids=run.missing_ids,
            )
        except RuntimeError:
            if profile.pop("retryDirectionChunk", False):
                maximum_chunk = int(profile["directionChunkSize"])
                chunk_index -= 1
                continue
            raise
        run.all_updates.extend(updates)
        _remember_chunk_updates(chunk, updates)
        deps.update_draft_job(
            job_id,
            performanceCompletedLines=run.directed_lines,
            performanceTotalLines=len(rows),
            message="演技設定を検証しています",
        )
        run.completed_chunks = chunk_index
        cursor += len(chunk)


def _execute_direction(job_id: str, request: deps.AiDirectionRequest, run: _DirectionRun) -> bool:
    """Run the job; False when only deterministic removals were requested and no model was used."""
    targets = _direction_targets(deps.read_project(), request)
    rows = run.rows = targets.rows
    job_tag_kinds = active_tag_kinds(rows) if request.expression_control == "tags" else None
    if not _requires_llm(request):
        render_line_ids = _apply_updates(request, [{"id": row["id"]} for row in rows])
        deps.update_draft_job(
            job_id,
            status="completed",
            phase="completed",
            performanceCompletedLines=len(rows),
            renderLineIds=render_line_ids,
            message="選択した演出を削除しました。",
            completedAt=deps.now_ms(),
        )
        return False
    deps.update_draft_job(job_id, status="generating", phase="direction", message="LLMからの応答を待っています…")
    debug_directory = deps.draft_debug_directory(job_id)
    profile = deps.build_direction_capability_profile(request)
    deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = profile
    deps.write_draft_debug_response(
        debug_directory / "direction-capability-profile.json",
        json.dumps(profile, ensure_ascii=False, indent=2),
    )
    _direct_chunks(job_id, request, run, targets, profile, debug_directory, job_tag_kinds)
    run.stage = "演出の反映"
    render_line_ids = _apply_updates(request, run.all_updates)
    deps.update_draft_job(
        job_id,
        status="completed",
        phase="completed",
        renderLineIds=render_line_ids, missingLineIds=run.missing_ids,
        message="AI演出を反映しました。" + (f"（自由タグ{len(run.tag_report.free_tags)}件）" if run.tag_report.free_tags else ""),
        completedAt=deps.now_ms(),
    )
    return True


def _fail_direction(job_id: str, request: deps.AiDirectionRequest, run: _DirectionRun, error: Exception) -> None:
    """Keep the chunks already accepted, write the failure report and mark the job failed."""
    all_updates = run.all_updates
    partial_applied_lines = 0
    partial_apply_error = ""
    render_line_ids: list[str] = []
    if run.stage.startswith("AI演出チャンク") and all_updates:
        try:
            render_line_ids = _apply_updates(request, all_updates)
            partial_applied_lines = run.directed_lines
        except Exception as apply_error:
            partial_apply_error = str(apply_error)
    try:
        failure_path = deps.draft_debug_directory(job_id) / "ai-direction-failure.json"
        deps.write_draft_debug_response(
            failure_path,
            json.dumps(
                {
                    "stage": run.stage,
                    "completedChunks": run.completed_chunks,
                    "acceptedLines": len(all_updates),
                    "partialAppliedLines": partial_applied_lines,
                    "partialApplyError": partial_apply_error,
                    "errorType": type(error).__name__,
                    "error": str(error),
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
    except OSError:
        pass
    deps.update_draft_job(
        job_id,
        status="failed",
        phase="failed",
        message=(
            f"AI演出を一部反映しました（適用済み {partial_applied_lines}行）。"
            if partial_applied_lines
            else "AI演出を反映しませんでした。"
        ),
        error=deps.user_facing_message(error),
        performanceCompletedLines=run.directed_lines,
        performanceTotalLines=len(run.rows),
        renderLineIds=render_line_ids,
        completedAt=deps.now_ms(),
    )


def run_ai_direction(job_id: str, request: deps.AiDirectionRequest) -> None:
    deps.DRAFT_LLM_THREAD_CONTEXT.job_id = job_id
    usage_card_id = deps.default_llm_card_id()
    run = _DirectionRun()
    try:
        if _execute_direction(job_id, request, run):
            deps.record_llm_usage(usage_card_id, "AI演出", True)
    except deps.GenerationCancelled:
        deps.update_draft_job(
            job_id,
            status="cancelled",
            phase="cancelled",
            message="AI演出をキャンセルしました。台本は変更していません。",
            completedAt=deps.now_ms(),
        )
        deps.record_llm_usage(usage_card_id, "AI演出", False, "cancelled")
    except Exception as error:
        _fail_direction(job_id, request, run, error)
        deps.record_llm_usage(usage_card_id, "AI演出", False, type(error).__name__)
    finally:
        deps.DRAFT_LLM_THREAD_CONTEXT.job_id = None
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = None
        with deps.DRAFT_LLM_RESPONSES_LOCK:
            deps.DRAFT_LLM_RESPONSES.pop(job_id, None)
deps.register(
    __name__,
    ["direct_performance_chunk", "run_ai_direction"],
)
