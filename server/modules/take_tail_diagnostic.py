"""Non-UI check for a v5 take whose speech is still loud at the very end (a cut tail).

v5 fills exactly the planned length, so a budget that is too short ends the file mid-word instead of
speeding the speech up (docs/notes/inference-findings.md, 2026-12-12). The result is recorded in the take
metadata and the log only; nothing is shown and nothing is regenerated.
"""

from __future__ import annotations

import logging
import math
import sys
import wave
from array import array
from pathlib import Path
from typing import Any

from server.modules.v5_pace import whole_line_pace_scope

LOGGER = logging.getLogger(__name__)

FRAME_SECONDS = 0.01
END_SECONDS = 0.05  # the last 50 ms
LOUD_END_DB = -30.0  # end level re the take's peak frame above which the end counts as loud
VOICED_DB = -40.0  # frames within 40 dB of the peak count as sound when measuring the trailing silence
MIN_TRAILING_SILENCE = 0.05
SILENT_PEAK_DBFS = -60.0  # a take whose loudest frame is below this has no speech to cut
# Standard library only: the released API bundle excludes numpy (tools/pyinstaller/scena-api.spec).
_TYPECODES = {1: "B", 2: "h", 4: next(code for code in ("i", "l") if array(code).itemsize == 4)}


def mono_samples(raw: bytes, width: int, channels: int) -> list[float]:
    """PCM bytes as one channel (the mean of all channels) at full scale 1.0."""
    data = array(_TYPECODES[width])
    data.frombytes(raw[: len(raw) - len(raw) % (width * channels)])
    if sys.byteorder == "big" and width > 1:
        data.byteswap()
    offset = 128.0 if width == 1 else 0.0
    scale = float(2 ** (8 * width - 1)) * channels
    if channels == 1:
        return [(value - offset) / scale for value in data]
    return [(sum(data[index:index + channels]) - offset * channels) / scale for index in range(0, len(data), channels)]


def frame_rms(samples: list[float], rate: int) -> tuple[list[float], int]:
    """RMS of each whole 10 ms frame (plus 1e-9, so a silent frame has a finite level) and the frame hop."""
    hop = max(1, int(rate * FRAME_SECONDS))
    return [math.sqrt(math.fsum(value * value for value in samples[start:start + hop]) / hop) + 1e-9
            for start in range(0, len(samples) // hop * hop, hop)], hop


def last_sounding_frame(levels: list[float]) -> int | None:
    """Index of the last frame within VOICED_DB of the loudest frame."""
    threshold = max(levels) + VOICED_DB
    return next((index for index in range(len(levels) - 1, -1, -1) if levels[index] > threshold), None)


def _samples(path: Path) -> tuple[list[float], int] | None:
    with wave.open(str(path), "rb") as audio:
        width, channels, rate = audio.getsampwidth(), audio.getnchannels(), audio.getframerate()
        raw = audio.readframes(audio.getnframes())
    if width not in _TYPECODES or channels <= 0 or rate <= 0:
        return None
    return mono_samples(raw, width, channels), rate


def tail_cut_diagnostic(path: Path) -> dict[str, Any] | None:
    """End level and trailing silence of a WAV, and whether the tail looks cut; None when unreadable."""
    try:
        loaded = _samples(path)
    except (OSError, EOFError, wave.Error, ValueError):
        return None
    if loaded is None:
        return None
    rms, _hop = frame_rms(*loaded)
    count = len(rms)
    if count < 1:
        return None
    level = [20 * math.log10(value) for value in rms]
    peak = max(level)
    end_frames = max(1, int(round(END_SECONDS / FRAME_SECONDS)))
    end_db = 20 * math.log10(math.fsum(rms[-end_frames:]) / len(rms[-end_frames:])) - peak
    sounding = last_sounding_frame(level)
    trailing = (count - 1 - sounding) * FRAME_SECONDS if sounding is not None else count * FRAME_SECONDS
    return {
        "endDb": round(end_db, 1),
        "trailingSilenceSeconds": round(trailing, 2),
        "suspectedCut": bool(peak > SILENT_PEAK_DBFS and end_db > LOUD_END_DB and trailing < MIN_TRAILING_SILENCE),
    }


def record_v5_take_details(take: dict[str, Any], model_text: str, speech_rate: float,
                           target_duration: float | None, tail: dict[str, Any]) -> None:
    """Metadata only: the pace scope 話速 added to the sent text (as synthesis_request decides) and the tail
    check with its retry, if any (v5_take_recovery.recover_cut_tail)."""
    pace = None if target_duration is not None else whole_line_pace_scope(model_text, speech_rate)
    if pace:
        take["paceScope"] = pace
    take.update(tail)
    diagnostic = tail.get("tailDiagnostic")
    if diagnostic and diagnostic["suspectedCut"]:
        LOGGER.warning("v5 take %s may end mid-speech: last 50 ms at %.1f dB re peak, %.2f s trailing silence",
                       take.get("id"), diagnostic["endDb"], diagnostic["trailingSilenceSeconds"])
