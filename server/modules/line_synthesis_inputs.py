"""Resolve the line inputs shared by synthesis and result acceptance."""

from __future__ import annotations

from typing import Any

from server.modules.speech_rate_range import clamp_speech_rate
from server.modules.v5_pace import is_v5
from server.registry import deps


def synthesis_is_v5() -> bool:
    """The one v5 decision for a line take: the model the worker actually runs (as synthesis_request reads it)."""
    return is_v5(deps.selected_model_capabilities())


def line_speech_timing(project: dict[str, Any], line: dict[str, Any], restore_take: dict[str, Any] | None = None) -> tuple[float, float | None]:
    saved_settings = restore_take.get("settings", {}) if restore_take is not None else {}
    v5 = synthesis_is_v5()
    # The stored 話速 is used inside the engine's range (v4.1 0.70-1.35, v5 0.5-2.0); the stored value is kept.
    speech_rate = clamp_speech_rate(
        saved_settings.get("speechRate") if restore_take is not None else line.get("speechRate"),
        clamp_speech_rate(project.get("settings", {}).get("speechRate"), 1.2, v5=v5), v5=v5,
    )
    target_duration = deps.normalize_target_duration(restore_take.get("targetDurationSeconds") if restore_take else line.get("targetDurationSeconds"))
    # A simultaneous cue member follows the other take's length only on v4.1; v5 keeps its predicted length
    # (forcing it cut speech short) and the cue stays aligned by its start offsets (cue_mix). A length the
    # author set on the line, or the one a restored take recorded, is still sent.
    if target_duration is None and not v5:
        target_duration = deps.linked_cue_target_duration(project, line, speech_rate)
    return speech_rate, target_duration


def line_spoken_text(project: dict[str, Any], line: dict[str, Any], restore_take: dict[str, Any] | None = None) -> tuple[str, set[str]]:
    if restore_take is not None and isinstance(restore_take.get("renderedText"), str):
        return restore_take["renderedText"].strip(), set()
    active_character_ids = {str(candidate.get("characterId", "")) for scene in project.get("scenes", []) if isinstance(scene, dict) for candidate in scene.get("lines", []) if isinstance(candidate, dict) if str(candidate.get("characterId", ""))}
    text, used_global_ids = deps.resolve_line_pronunciations(
        str(line.get("text", "")),
        line.get("pronunciations"),
        str(line.get("characterId", "")),
        active_character_ids,
        deps.combined_pronunciation_entries(project),
    )
    return text.strip(), used_global_ids
