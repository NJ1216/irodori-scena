"""The non-UI tail-cut check of v5 takes: loud to the last 50 ms with no trailing silence (2026-12-12 JST)."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import math
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from server.app import app  # noqa: F401  (registers the backend dependencies)
from server.modules.take_tail_diagnostic import tail_cut_diagnostic
from server.modules.v5_take_recovery import trim_trailing_silence
from test_v5_line_generation import V5, V41, FakeWorker, generate_line

RATE = 24_000


def write_tone(path: Path, segments: list[tuple[float, float]]) -> None:
    """Mono 16-bit WAV of (seconds, amplitude) segments of a 220 Hz tone; amplitude 0 is silence."""
    samples = []
    for seconds, amplitude in segments:
        samples += [int(amplitude * 32767 * math.sin(2 * math.pi * 220 * n / RATE)) for n in range(int(seconds * RATE))]
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        audio.writeframes(b"".join(int(value).to_bytes(2, "little", signed=True) for value in samples))


class TailDiagnosticTests(unittest.TestCase):
    def diagnose(self, segments):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "take.wav"
            write_tone(path, segments)
            return tail_cut_diagnostic(path)

    def test_speech_loud_to_the_last_sample_is_a_suspected_cut(self) -> None:
        result = self.diagnose([(0.2, 0.0), (1.0, 0.5)])
        self.assertTrue(result["suspectedCut"])
        self.assertGreater(result["endDb"], -30)
        self.assertLess(result["trailingSilenceSeconds"], 0.05)

    def test_speech_followed_by_silence_is_not_a_cut(self) -> None:
        result = self.diagnose([(1.0, 0.5), (0.3, 0.0)])
        self.assertFalse(result["suspectedCut"])
        self.assertGreaterEqual(result["trailingSilenceSeconds"], 0.25)

    def test_a_decayed_quiet_end_is_not_a_cut(self) -> None:
        result = self.diagnose([(1.0, 0.5), (0.1, 0.05), (0.1, 0.002)])
        self.assertFalse(result["suspectedCut"])

    def test_silence_or_unreadable_audio_is_not_judged(self) -> None:
        self.assertFalse(self.diagnose([(0.5, 0.0)])["suspectedCut"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.wav"
            path.write_bytes(b"not a wav")
            self.assertIsNone(tail_cut_diagnostic(path))


class WithoutNumpyTests(unittest.TestCase):
    """The released API bundle excludes numpy (tools/pyinstaller/scena-api.spec); every v5 take runs this check."""

    def test_the_check_and_the_trim_run_without_numpy(self) -> None:
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {"numpy": None}):
            path = Path(directory) / "take.wav"
            write_tone(path, [(0.2, 0.0), (1.0, 0.5)])
            self.assertTrue(tail_cut_diagnostic(path)["suspectedCut"])
            write_tone(path, [(0.5, 0.5), (1.0, 0.0)])
            self.assertAlmostEqual(trim_trailing_silence(path), 0.75, places=2)


class ScriptedWorker(FakeWorker):
    """Writes one scripted clip per request, in order; an Exception entry makes that request fail."""

    def __init__(self, clips) -> None:
        super().__init__()
        self.clips = list(clips)

    def __call__(self, engine, request, *, background, should_cancel=None):
        self.requests.append(request)
        clip = self.clips.pop(0)
        if isinstance(clip, Exception):
            raise clip
        write_tone(Path(request["output"]), clip)
        return {"outputs": [request["output"]], "execution": {"optimizationProfile": "upstream-eager"}}


CUT = [(0.1, 0.0), (0.5, 0.5)]  # loud to the last sample
CLEAN_LONG_TAIL = [(0.1, 0.0), (0.6, 0.5), (1.0, 0.0)]  # the retry: speech, then 1 s of silence


class RetryTests(unittest.TestCase):
    def generate(self, capabilities, clips):
        worker = ScriptedWorker(clips)
        with patch("test_v5_line_generation.FakeWorker", return_value=worker):
            return generate_line(capabilities, {"speechRate": 1.0}, with_take=True, all_requests=True)

    def test_a_cut_v5_take_is_regenerated_once_at_scale_1_15_and_the_retry_is_kept_trimmed(self) -> None:
        with self.assertLogs("server.modules.v5_take_recovery", level="WARNING"):
            requests, take = self.generate(V5, [CUT, CLEAN_LONG_TAIL])
        self.assertEqual([request["durationScale"] for request in requests], [1.0, 1.15])
        first, retry = requests
        self.assertEqual({k: v for k, v in first.items() if k not in {"durationScale", "output"}},
                         {k: v for k, v in retry.items() if k not in {"durationScale", "output"}})  # same seed and inputs
        record = take["tailRetry"]
        self.assertEqual((record["kept"], record["durationScale"]), ("retry", 1.15))
        self.assertTrue(record["firstDiagnostic"]["suspectedCut"])
        self.assertFalse(record["retryDiagnostic"]["suspectedCut"])
        self.assertEqual(take["tailDiagnostic"], record["retryDiagnostic"])
        self.assertAlmostEqual(record["trimmedSeconds"], 0.75, delta=0.02)
        self.assertAlmostEqual(take["durationSeconds"], 0.1 + 0.6 + 0.25, delta=0.02)  # the kept file is the trimmed retry

    def test_a_clean_take_is_not_retried_or_changed(self) -> None:
        requests, take = self.generate(V5, [CLEAN_LONG_TAIL])
        self.assertEqual(len(requests), 1)
        self.assertNotIn("tailRetry", take)
        self.assertFalse(take["tailDiagnostic"]["suspectedCut"])
        self.assertAlmostEqual(take["durationSeconds"], 1.7, delta=0.01)  # no trim without a retry

    def test_a_retry_that_is_cut_too_is_still_kept_and_logged(self) -> None:
        with self.assertLogs("server.modules.take_tail_diagnostic", level="WARNING"):
            requests, take = self.generate(V5, [CUT, CUT])
        self.assertEqual(len(requests), 2)
        self.assertEqual(take["tailRetry"]["kept"], "retry")
        self.assertTrue(take["tailDiagnostic"]["suspectedCut"])

    def test_a_failed_retry_keeps_the_first_take(self) -> None:
        requests, take = self.generate(V5, [CUT, RuntimeError("worker crashed")])
        self.assertEqual(len(requests), 2)
        self.assertEqual((take["tailRetry"]["kept"], take["tailRetry"]["error"]), ("first", "RuntimeError"))
        self.assertTrue(take["tailDiagnostic"]["suspectedCut"])
        self.assertAlmostEqual(take["durationSeconds"], 0.6, delta=0.01)

    def test_v41_take_is_not_checked_or_retried(self) -> None:
        requests, take = self.generate(V41, [CUT])
        self.assertEqual(len(requests), 1)
        self.assertNotIn("tailDiagnostic", take)
        self.assertNotIn("tailRetry", take)


class TrimTests(unittest.TestCase):
    def test_trailing_silence_is_cut_to_a_quarter_second(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "take.wav"
            write_tone(path, [(0.5, 0.5), (1.0, 0.0)])
            self.assertAlmostEqual(trim_trailing_silence(path), 0.75, delta=0.02)
            with wave.open(str(path)) as audio:
                self.assertAlmostEqual(audio.getnframes() / RATE, 0.75, delta=0.02)
            self.assertEqual(trim_trailing_silence(path), 0.0)  # a short tail is kept as it is


if __name__ == "__main__":
    unittest.main()
