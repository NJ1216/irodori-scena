"""話速 (speech rate) range per engine generation: the one source for the UI limits, AI ranges and generation.

v4.1 (and the older non-v5 models, which read 話速 the same way as `duration_scale = 1/rate`) is limited to the
measured safe range: 0.5 invents extra speech, 1.6 and 2.0 cut ends and drop words (docs/notes/inference-findings.md,
"v4.1 話速 safe range"). v5 reads 話速 as a whole-line pace band (v5_pace.py) and keeps the stored range. Stored
values are never rewritten; a value outside the engine range is clamped only where it is used.
"""

from __future__ import annotations

import math
from typing import Any

V41_SPEECH_RATE_RANGE = (0.7, 1.35)
V5_SPEECH_RATE_RANGE = (0.5, 2.0)
# What project values and requests may hold: either engine's range, so switching engines loses nothing.
STORED_SPEECH_RATE_MIN, STORED_SPEECH_RATE_MAX = V5_SPEECH_RATE_RANGE
# The AI rate range a form starts with, on both engines (0.7 and 0.85 are the same <slow> band on v5).
DEFAULT_AI_SPEECH_RATE_MIN, DEFAULT_AI_SPEECH_RATE_MAX = V41_SPEECH_RATE_RANGE


def speech_rate_range(v5: bool) -> tuple[float, float]:
    return V5_SPEECH_RATE_RANGE if v5 else V41_SPEECH_RATE_RANGE


def speech_rate_range_capability(v5: bool) -> dict[str, float]:
    low, high = speech_rate_range(v5)
    return {"min": low, "max": high}


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def clamp_speech_rate(value: Any, default: float, *, v5: bool) -> float:
    """The rate the engine is given: the value (or the default when it is not a number) inside the engine range."""
    low, high = speech_rate_range(v5)
    rate = _number(value)
    if rate is None:
        rate = default
    return round(max(low, min(high, rate)), 2)


def fit_speech_rate_range(low: float, high: float, *, v5: bool) -> tuple[float, float]:
    """An AI rate range inside the engine range; an ordered range stays ordered."""
    return clamp_speech_rate(low, low, v5=v5), clamp_speech_rate(high, high, v5=v5)


_RANGE_FIELDS = (("performance_speech_rate_min", "performance_speech_rate_max"), ("speech_rate_min", "speech_rate_max"))


def engine_speech_rate_fields(request: Any, *, v5: bool) -> dict[str, float]:
    """The request's AI rate ranges fitted into the engine range. The project 話速 (`speech_rate`) is kept as sent:
    it is the default an AI-inserted line stores, so it is clamped only where it is read (`request_speech_rate`)."""
    update: dict[str, float] = {}
    for low_key, high_key in _RANGE_FIELDS:
        if hasattr(request, low_key) and hasattr(request, high_key):
            update[low_key], update[high_key] = fit_speech_rate_range(
                getattr(request, low_key), getattr(request, high_key), v5=v5)
    return update


def request_speech_rate(request: Any) -> float:
    """The request's project 話速 inside its job's engine range, for prompts and estimates (not for storing)."""
    return clamp_speech_rate(getattr(request, "speech_rate", None), 1.2, v5=getattr(request, "expression_control", "emoji") == "tags")
