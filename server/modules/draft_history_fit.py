"""Fit a dialogue call into a small local context by leaving out the oldest accepted lines in whole blocks.

A small context only means smaller pieces and more calls, never a shorter script (docs/notes/ai-draft-pipeline.md,
small contexts). The plan and the outline always stay. The history keeps its most recent block and the current scenes'
own lines; the cut is sticky for the job and moves in block steps, so the history stays append-only between cuts and
a local KV cache keeps reusing it. Only when that is not enough do the oldest finished scenes of the completion ledger
lose their description (their IDs, the finished chapters and their closing states stay), the most recent ones keep it.
"""
from __future__ import annotations

from typing import Any, Callable

from server.registry import deps
from server.modules.draft_call_fit import dialogue_request_targets, output_reservation

HISTORY_BLOCK_LINES = 16  # the history's cache block (llm_prompt_profile.history_block_ends)
# A local model's history window, whatever its context (docs/notes/ai-draft-pipeline.md, history window): at least
# HISTORY_WINDOW_LINES recent lines, cut in steps of HISTORY_WINDOW_STEP (two cache blocks), so 40-71 lines are sent.
HISTORY_WINDOW_LINES = 40
HISTORY_WINDOW_STEP = 2 * HISTORY_BLOCK_LINES
MIN_USEFUL_CHARACTERS = 400  # the smallest development capacity (draft_schedule.development_capacity)
LEDGER_KEPT_DESCRIPTIONS = 3
LEDGER_STEP = 4
# The last resort when not even a minimum piece fits (docs/notes/ai-draft-pipeline.md, small contexts): a ledger whose
# growing lists are bounded, then a history of only its last lines. ai_job_f4ca3339a221 (8,192) failed its ending with
# draft_context_insufficient when the sent input reached 6,557 tokens.
MINIMUM_PIECE_CHARACTERS = 160
LEDGER_BOUNDED = 1 << 30  # a `compacted` value: every description out, and only the recent IDs and closing states
LEDGER_BOUNDED_SOURCES = 4
LEDGER_BOUNDED_STATES = 2
MINIMUM_HISTORY_LINES = 4


def job_context(profile: dict[str, Any]) -> Any:
    return profile.get("jobContext", profile.get("dialogueContext", profile.get("contextCeiling")))


def protected_start(lines: list[dict[str, Any]], sources: list[str]) -> int:
    """The earliest line that must stay: the most recent block's worth of lines, and every line of the scenes being
    written. Cuts land on block boundaries until they reach this floor (a floor on a boundary instead kept up to 31
    lines and halved an 8,192 context's piece in the recorded replay)."""
    floor = max(0, len(lines) - HISTORY_BLOCK_LINES)
    own = next((index for index, line in enumerate(lines) if line.get("development_id") in sources), None)
    return floor if own is None else min(floor, own)


def window_start(count: int) -> int:
    """The first line a local model's history window sends: whole steps of the oldest lines while at least
    HISTORY_WINDOW_LINES stay. It only moves forward as the history grows, so between two moves the history is
    append-only and a local KV cache keeps reusing it."""
    return max(0, (count - HISTORY_WINDOW_LINES) // HISTORY_WINDOW_STEP * HISTORY_WINDOW_STEP)


def compact_ledger(ledger: dict[str, Any] | None, compacted: int) -> dict[str, Any] | None:
    """The ledger with the first `compacted` finished scenes reduced to their IDs. LEDGER_BOUNDED also keeps only the
    last LEDGER_BOUNDED_SOURCES IDs and LEDGER_BOUNDED_STATES closing states, and counts the earlier scenes."""
    if not ledger or compacted <= 0:
        return ledger
    sources = [{"source_id": item.get("source_id")} if index < compacted and isinstance(item, dict) else item
               for index, item in enumerate(ledger.get("completed_sources", []))]
    if compacted < LEDGER_BOUNDED:
        return {**ledger, "completed_sources": sources}
    earlier = max(0, len(sources) - LEDGER_BOUNDED_SOURCES)
    return {**ledger, "completed_sources": sources[earlier:],
            **({"earlier_completed_source_count": earlier} if earlier else {}),
            "confirmed_closing_states": list(ledger.get("confirmed_closing_states", []))[-LEDGER_BOUNDED_STATES:]}


def fit_history(
    system: str, build_user: Callable[[int, int], dict[str, Any]], lines: list[dict[str, Any]], sources: list[str],
    requested: int, extra_output_tokens: int = 0, ledger_entries: int = 0, window: bool = False,
) -> tuple[dict[str, Any], int]:
    """(user message, first history line sent). `build_user(history_start, compacted_ledger_entries)`. With `window`
    (a local model) the history is the window_start window; then, as for every model, whole blocks of the oldest
    accepted lines and the oldest ledger descriptions are left out while the input and the output of
    min(requested, 400) characters do not fit the job's context."""
    profile = deps.active_draft_capability_profile()
    profile = profile if isinstance(profile, dict) else {}
    limit = protected_start(lines, sources)
    start = min(max(int(profile.get("historyStart") or 0), window_start(len(lines)) if window else 0), limit)
    user = build_user(start, 0)
    context = job_context(profile)
    if not isinstance(context, int):
        _remember(profile, start)
        return user, start
    targets = dialogue_request_targets(user)
    average_line = max(20, requested / max(1, targets["recommended_new_line_count"]))
    useful = output_reservation(min(requested, MIN_USEFUL_CHARACTERS), average_line) + extra_output_tokens

    def room() -> int:
        return context - deps.estimate_llm_input_tokens(system, user) - deps.DRAFT_CONTEXT_SAFETY_MARGIN

    while room() < useful and start < limit:
        start = min(limit, (start // HISTORY_BLOCK_LINES + 1) * HISTORY_BLOCK_LINES)
        user = build_user(start, 0)
    compacted, most = 0, max(0, ledger_entries - LEDGER_KEPT_DESCRIPTIONS)
    while room() < useful and compacted < most:
        compacted = min(most, compacted + LEDGER_STEP)
        user = build_user(start, compacted)
    # Last resort, only when not even a minimum piece fits: a small context means more calls, never a missing scene.
    minimum = output_reservation(min(requested, MINIMUM_PIECE_CHARACTERS), average_line) + extra_output_tokens
    if room() < minimum and ledger_entries:
        user = build_user(start, compacted := LEDGER_BOUNDED)
    floor = max(start, len(lines) - MINIMUM_HISTORY_LINES)
    while room() < minimum and start < floor:
        start = min(floor, start + MINIMUM_HISTORY_LINES)
        user = build_user(start, compacted)
    _remember(profile, start)
    return user, start


def _remember(profile: dict[str, Any], start: int) -> None:
    if start:
        # Diagnostics: how often the job's cut moved forward (forward-pipeline.json historyTrims).
        profile["historyTrims"] = int(profile.get("historyTrims") or 0) + int(start > int(profile.get("historyStart") or 0))
        profile["historyStart"] = start
