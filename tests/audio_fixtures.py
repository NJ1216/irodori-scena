"""Tiny silent WAV writers shared by the take, media and reference tests."""

from __future__ import annotations

import wave
from pathlib import Path


def write_wav(path: Path, frames: int = 8, *, rate: int = 8_000, seconds: float | None = None) -> None:
    """Write a mono 16-bit silent WAV of `frames` frames (or `seconds` seconds) at `rate` Hz."""
    if seconds is not None:
        frames = int(seconds * rate)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\0\0" * frames)


def write_silence(path: Path) -> None:
    """A 24 kHz clip of 24 silent frames: the stand-in for a generated take."""
    write_wav(path, 24, rate=24_000)
