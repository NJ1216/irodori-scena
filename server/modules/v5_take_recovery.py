"""One automatic retry for a v5 take whose speech is still loud at the very end (a cut tail).

A deliberate deviation from "let v5 predict the length" (v5 support design, section 9): v5 sometimes plans a
budget too short for the speech even at its own predicted length (measured 2026-12-12 JST, e.g. a slow
exclamation ending in a long vowel). When tail_cut_diagnostic suspects a cut, the take is generated once more
with the same seed and inputs and duration_scale 1.15 (not derived from 話速), the retry's trailing silence
beyond 0.25 s is trimmed, and the retry is kept. Metadata and log only; nothing is shown.
"""

from __future__ import annotations

import logging
import time
import wave
from pathlib import Path
from typing import Any, Callable

from server.modules.take_tail_diagnostic import FRAME_SECONDS, VOICED_DB, tail_cut_diagnostic
from server.registry import deps

LOGGER = logging.getLogger(__name__)

RETRY_DURATION_SCALE = 1.15
KEEP_TAIL_SECONDS = 0.25  # natural tail kept after the last sounding frame


def trim_trailing_silence(path: Path, keep_seconds: float = KEEP_TAIL_SECONDS) -> float:
    """Cut the trailing silence after the last sounding frame down to `keep_seconds`; returns seconds removed."""
    import numpy as np  # loaded on use: the API must import without numpy (tests/test_bundle_dependencies.py)

    with wave.open(str(path), "rb") as audio:
        params = audio.getparams()
        raw = audio.readframes(params.nframes)
    if params.sampwidth != 2 or params.nframes == 0:
        return 0.0
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float64).reshape(-1, params.nchannels).mean(axis=1)
    hop = max(1, int(params.framerate * FRAME_SECONDS))
    count = len(samples) // hop
    if count < 1:
        return 0.0
    level = 20 * np.log10(np.sqrt(np.mean(samples[: count * hop].reshape(count, hop) ** 2, axis=1)) + 1e-9)
    sounding = np.flatnonzero(level > level.max() + VOICED_DB)
    if not len(sounding):
        return 0.0
    end = min(params.nframes, (int(sounding[-1]) + 1) * hop + int(keep_seconds * params.framerate))
    if end >= params.nframes:
        return 0.0
    with wave.open(str(path), "wb") as audio:
        audio.setparams(params)
        audio.writeframes(raw[: end * params.nchannels * params.sampwidth])
    return round((params.nframes - end) / params.framerate, 2)


def recover_cut_tail(path: Path, rerun: Callable[[Path, float], None]) -> dict[str, Any]:
    """Check a v5 take and, when its tail looks cut, regenerate it once into `path`; returns take metadata.

    `rerun(output, duration_scale)` generates the same request with the given duration scale.
    """
    first = tail_cut_diagnostic(path)
    if first is None:
        return {}
    if not first["suspectedCut"]:
        return {"tailDiagnostic": first}
    retry_path = path.with_name(f".retry-{path.name}")
    started = time.perf_counter()
    record: dict[str, Any] = {"durationScale": RETRY_DURATION_SCALE, "firstDiagnostic": first}
    try:
        rerun(retry_path, RETRY_DURATION_SCALE)
        record["trimmedSeconds"] = trim_trailing_silence(retry_path)
        second = tail_cut_diagnostic(retry_path)
        retry_path.replace(path)  # the first take is cut, so the retry is kept even if it is cut too
        record.update(retryDiagnostic=second, kept="retry")
    except deps.GenerationCancelled:
        raise
    except Exception as error:  # the first take stays usable; the failure is recorded, not shown
        record.update(kept="first", error=type(error).__name__)
        second = first
    finally:
        retry_path.unlink(missing_ok=True)
    record["retrySeconds"] = round(time.perf_counter() - started, 2)
    LOGGER.warning("v5 take tail looked cut (%.1f dB, %.2f s silence); retried at duration scale %.2f, kept %s",
                   first["endDb"], first["trailingSilenceSeconds"], RETRY_DURATION_SCALE, record["kept"])
    return {"tailDiagnostic": second, "tailRetry": record}
