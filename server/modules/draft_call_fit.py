"""Reduce new work, preserving author/cast context, before a dialogue send."""
from __future__ import annotations

import math

from server.registry import deps
from server.modules.draft_scene_settlement import PIECE_COMPLETE_RATIO
from server.modules.ollama_context import DraftContextError


def fit_dialogue_request(request, system, user, requested, token_budget, extra_output_tokens=0, maximum_ratio=None):
    """(sources, requested characters, output tokens); extra_output_tokens is output written before the dialogue
    (a single-stage call's title, cast introductions and outline) and is reserved on top of it. maximum_ratio lets a
    call that cannot be followed by a re-measured one write up to that multiple of the target (and reserves it)."""
    profile = deps.active_draft_capability_profile() or {}
    context = profile.get("jobContext", profile.get("dialogueContext", profile.get("contextCeiling")))
    sections = user["sections"]
    packet = next(section["current_packet"] for section in sections if "current_packet" in section)
    final_sources = {chapter["beats"][-1].split("|", 1)[0] for chapter in packet
                     if chapter.get("final_conclusion") and chapter.get("beats")}
    targets = dialogue_request_targets(user)
    average_line = max(20, requested / max(1, targets["recommended_new_line_count"]))
    provider_limit = profile.get("providerOutputTokenLimit")
    if (extra_output_tokens or maximum_ratio) and isinstance(provider_limit, int) and provider_limit > 0:
        # The job budget covers the dialogue only; the header (and a single call's headroom) comes on top, within the
        # known provider limit. With an unknown limit the budget is never raised and the header is taken out of the
        # dialogue share instead.
        dialogue = token_budget if not maximum_ratio else max(
            token_budget, output_reservation(math.ceil(requested * maximum_ratio), average_line))
        token_budget = max(token_budget, min(dialogue + extra_output_tokens, provider_limit))
    safe_tokens = token_budget
    for _ in range(4):
        input_tokens = deps.estimate_llm_input_tokens(system, user)
        if isinstance(context, int):
            safe_tokens = min(token_budget, context - input_tokens - deps.DRAFT_CONTEXT_SAFETY_MARGIN)
        if safe_tokens < output_reservation(80, average_line) + extra_output_tokens:
            raise DraftContextError(
                f"固定必須入力 {input_tokens} + 80文字分の出力予約 + 安全余白 "
                f"{deps.DRAFT_CONTEXT_SAFETY_MARGIN} tokenがContext {context} tokenへ収まりません。")
        capacity = min(requested, max(80, math.floor(
            (safe_tokens - 416 - extra_output_tokens) / (1.7 + 64 / average_line))))
        sources = [str(beat).split("|", 1)[0] for chapter in packet for beat in chapter.get("beats", [])]
        if len(sources) > 1 and capacity < requested:
            # Drop the last requested scene; it stays untouched in the job queue.
            packet[-1] = {**packet[-1], "beats": packet[-1]["beats"][:-1]}
            if not packet[-1]["beats"]:
                packet.pop()
            for chapter in packet:
                chapter["final_conclusion"] = any(beat.split("|", 1)[0] in final_sources for beat in chapter["beats"])
            continue
        line_count = max(1, math.ceil(capacity / average_line))
        if sources and set(sources) <= final_sources and capacity < PIECE_COMPLETE_RATIO * requested:
            # An ending the context only fits in pieces: a piece that leaves it under 70% of the request does not
            # conclude yet, the last one does (ai_job_046601523641 closed its 360-character ending in a 134-character
            # piece, then closed it again in the next one).
            for chapter in packet:
                chapter["final_conclusion"] = False
        requested = capacity
        targets.update(target_new_spoken_characters=requested,
                       minimum_new_spoken_characters=math.floor(requested * .95),
                       maximum_new_spoken_characters=math.ceil(requested * (maximum_ratio or 1.05)),
                       recommended_new_line_count=line_count,
                       source_target_characters=deps.allocate_source_targets(
                           sources, requested, targets.get("source_target_characters", {})))
        targets["source_recommended_line_count"] = deps.allocate_source_targets(
            sources, line_count, targets["source_target_characters"])
        break
    reserved = math.ceil(requested * maximum_ratio) if maximum_ratio else requested
    # Whether the context, not the output budget, made this piece smaller (draft_dialogue_job._scale_call_limit).
    profile["contextCapped"] = safe_tokens < token_budget
    return sources, requested, min(safe_tokens, output_reservation(reserved, average_line) + extra_output_tokens)


def dialogue_request_targets(user):
    """The current request's numbers (targets, allocation, line count) of a dialogue user message: `current_request`
    in the v5 append-only layout, `accepted_dialogue_and_current_request` in the pinned v4.1 one."""
    return next(section[key] for section in user["sections"] for key in REQUEST_SECTION_KEYS if key in section)


REQUEST_SECTION_KEYS = ("current_request", "accepted_dialogue_and_current_request")


def output_reservation(characters, average_line=30):
    """Reserve Japanese text plus per-row JSON and optional acting fields."""
    return math.ceil(characters * 1.7 + math.ceil(characters / average_line) * 64 + 352)
