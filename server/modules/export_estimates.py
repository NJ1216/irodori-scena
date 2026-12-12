from __future__ import annotations

from typing import Any
from server.modules.annotation_filter import strip_v5_markup
from server.modules.speech_rate_range import clamp_speech_rate
from server.modules.v5_pace import V5_CHARACTERS_PER_SECOND, v5_length_factor
from server.registry import deps


def estimated_line_seconds(text: str, rate: float, *, v5: bool = False) -> float:
    """Spoken length of one line. v4.1: 5.5 characters per second times the rate (its duration_scale is 1/rate),
    plus 0.45 s per tail-event emoji. v5: the measured 5.0 characters per second of an untagged line, times the
    whole-line pace the line is sent with (話速 or the author's own whole-line scope, v5_pace.py); markup and
    emoji are not spoken (tags take no time in the estimate: not measured)."""
    if v5:
        spoken = strip_v5_markup(deps.strip_draft_emojis(text))
        return len(spoken) / V5_CHARACTERS_PER_SECOND * v5_length_factor(text, rate)
    events = sum(text.count(emoji) for emoji in deps.TAIL_EVENT_EMOJIS)
    return len(deps.strip_draft_emojis(text)) / max(1.0, 5.5 * rate) + events * 0.45


def estimated_draft_seconds(scenes: list[dict[str, Any]], *, default_rate: float = 1.0,
                            default_gap: float = 0.0, v5: bool = False) -> float:
    """Spoken length of the scenes (estimated_line_seconds, the line rate normalized like synthesis), plus each
    cue's gap; a line without its own rate or gap uses the defaults (playback uses the project's)."""
    unit_durations: list[float] = []
    gaps: list[float] = []
    for scene in scenes:
        for cue in deps.cue_groups(scene.get("lines", [])):
            durations = [
                estimated_line_seconds(str(line.get("text", "")),
                                       clamp_speech_rate(line.get("speechRate"), default_rate, v5=v5), v5=v5)
                for line in cue
            ]
            unit_durations.append(max(durations, default=0.0))
            gap = deps._strict_float(cue[0].get("gapSeconds"))
            gaps.append(max(-9999.0, min(9999.0, gap if gap is not None else default_gap)))
    if not unit_durations:
        return 0.0
    starts, _ = deps.effective_unit_starts(unit_durations, gaps)
    return round(starts[-1] + unit_durations[-1], 1)


def draft_playback_seconds(scenes: list[dict[str, Any]], settings: dict[str, Any], *, v5: bool = False) -> float:
    """The draft length as played back: a line without its own rate or gap takes the project's speechRate (as
    synthesis does) and lineGap (as the timeline does). The target, the mid-run re-measure and the completion
    check all use this (docs/notes/ai-draft-pipeline.md); `v5` reads the lines as v5 speaks them."""
    gap = deps._strict_float(settings.get("lineGap"))
    return estimated_draft_seconds(
        scenes, default_rate=clamp_speech_rate(settings.get("speechRate"), 1.2, v5=v5),
        default_gap=0.7 if gap is None else gap, v5=v5)
