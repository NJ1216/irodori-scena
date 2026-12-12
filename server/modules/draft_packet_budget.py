"""Bounded, duration-aware dialogue packets independent of story chapter count."""
from __future__ import annotations

from server.modules.export_estimates import draft_playback_seconds
from server.modules.v5_pace import PACE_LENGTH_FACTORS, V5_CHARACTERS_PER_SECOND, pace_scope_for_rate


# The dialogue prompt's line length before any line is accepted (draft_dialogue_prompt's average_line_length).
TYPICAL_LINE_CHARACTERS = 45
CENTER_SECONDS_PER_MINUTE = 60  # the middle of the accepted band (50-70 s per target minute)
UPPER_SECONDS_PER_MINUTE = 70  # the band's upper bound; an overrun is absorbed here before middle scenes shrink
NEUTRAL_LINE_RATE = 1.0  # the neutral `rate` the dialogue prompt shows; the project speech rate is not sent to it


def expected_line_rate(request) -> float:
    """The rate the dialogue lines are read at: each line carries the model's own rate within the performance range."""
    low, high = request.performance_speech_rate_min, request.performance_speech_rate_max
    return min(max(NEUTRAL_LINE_RATE, low), high)


def _tags_job(request) -> bool:
    return getattr(request, "expression_control", "emoji") == "tags"


def _seconds_per_spoken_character(request) -> float:
    """As estimated_line_seconds reads a line at the expected rate: v4.1 5.5 characters per second times the
    rate; v5 (a tags job) 5.0 characters per second times the whole-line pace that rate is sent with."""
    rate = expected_line_rate(request)
    if _tags_job(request):
        return PACE_LENGTH_FACTORS.get(pace_scope_for_rate(rate) or "", 1.0) / V5_CHARACTERS_PER_SECOND
    return 1 / (5.5 * rate)


def duration_character_target(request) -> int:
    """Spoken characters for the middle of the accepted band (60 s per target minute), by the same reading of
    a line as draft_playback_seconds (_seconds_per_spoken_character), plus the project's line gap per line
    (docs/notes/ai-draft-pipeline.md)."""
    per_character = (_seconds_per_spoken_character(request)
                     + max(0, request.line_gap) / TYPICAL_LINE_CHARACTERS)
    return max(160, round(request.target_minutes * 60 / per_character))


def accepted_duration(drafted, request) -> float:
    """The accepted dialogue's playback length, measured like the completion check (draft_playback_seconds); the
    request carries the project's speech rate and line gap."""
    scenes = [{"lines": [{"text": row["text"],
                          "speechRate": (row.get("integrated_direction") or {}).get("rate"),
                          "gapSeconds": (row.get("integrated_direction") or {}).get("gap")}
                         for row in item["dialogue"].get("lines", [])]} for item in drafted]
    return draft_playback_seconds(scenes, {"speechRate": request.speech_rate, "lineGap": request.line_gap},
                                  v5=_tags_job(request))


def remaining_character_target(drafted, request, accepted: int, original: int, *,
                               seconds_per_minute: int = CENTER_SECONDS_PER_MINUTE) -> int:
    """Characters that bring the accepted dialogue to `seconds_per_minute` of the target, at its measured pace;
    `original` is the center target used before anything is accepted."""
    seconds = accepted_duration(drafted, request)
    if seconds <= 0 or accepted <= 0:
        return round(original * seconds_per_minute / CENTER_SECONDS_PER_MINUTE)
    return accepted + max(0, round((request.target_minutes * seconds_per_minute - seconds) * accepted / seconds))


