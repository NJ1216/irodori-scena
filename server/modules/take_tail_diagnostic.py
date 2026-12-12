"""Non-UI check for a v5 take whose speech is still loud at the very end (a cut tail).

v5 fills exactly the planned length, so a budget that is too short ends the file mid-word instead of
speeding the speech up (docs/notes/inference-findings.md, 2026-12-12). The result is recorded in the take
metadata and the log only; nothing is shown and nothing is regenerated.
"""

from __future__ import annotations

import logging
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any

from server.modules.v5_pace import whole_line_pace_scope

if TYPE_CHECKING:
    import numpy as np

LOGGER = logging.getLogger(__name__)

FRAME_SECONDS = 0.01
END_SECONDS = 0.05  # the last 50 ms
LOUD_END_DB = -30.0  # end level re the take's peak frame above which the end counts as loud
VOICED_DB = -40.0  # frames within 40 dB of the peak count as sound when measuring the trailing silence
MIN_TRAILING_SILENCE = 0.05
SILENT_PEAK_DBFS = -60.0  # a take whose loudest frame is below this has no speech to cut
_DTYPE_NAMES = {1: "uint8", 2: "int16", 4: "int32"}


def _samples(path: Path) -> tuple[np.ndarray, int] | None:
    import numpy as np  # loaded on use: the API must import without numpy (tests/test_bundle_dependencies.py)

    with wave.open(str(path), "rb") as audio:
        width, channels, rate = audio.getsampwidth(), audio.getnchannels(), audio.getframerate()
        raw = audio.readframes(audio.getnframes())
    if width not in _DTYPE_NAMES or channels <= 0 or rate <= 0:
        return None
    data = np.frombuffer(raw, dtype=_DTYPE_NAMES[width]).astype(np.float64)
    if width == 1:
        data -= 128.0
    data /= float(2 ** (8 * width - 1))  # full scale = 1.0
    return data[: len(data) - len(data) % channels].reshape(-1, channels).mean(axis=1), rate


def tail_cut_diagnostic(path: Path) -> dict[str, Any] | None:
    """End level and trailing silence of a WAV, and whether the tail looks cut; None when unreadable."""
    import numpy as np

    try:
        loaded = _samples(path)
    except (OSError, EOFError, wave.Error, ValueError):
        return None
    if loaded is None:
        return None
    samples, rate = loaded
    hop = max(1, int(rate * FRAME_SECONDS))
    count = len(samples) // hop
    if count < 1:
        return None
    rms = np.sqrt(np.mean(samples[: count * hop].reshape(count, hop) ** 2, axis=1)) + 1e-9
    level = 20 * np.log10(rms)
    peak = float(level.max())
    end_frames = max(1, int(round(END_SECONDS / FRAME_SECONDS)))
    end_db = float(20 * np.log10(rms[-end_frames:].mean()) - peak)
    sounding = np.flatnonzero(level > peak + VOICED_DB)
    trailing = (count - 1 - int(sounding[-1])) * FRAME_SECONDS if len(sounding) else count * FRAME_SECONDS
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
