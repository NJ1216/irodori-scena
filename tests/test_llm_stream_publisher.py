from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules.llm_stream_transport import StreamPublisher
from server.registry import deps


class StreamPublisherTests(unittest.TestCase):
    def test_progress_is_throttled_by_length_and_time(self) -> None:
        seen: list[int] = []
        publisher = StreamPublisher(lambda text: seen.append(len(text)), None)
        with patch("server.modules.llm_stream_transport.time.monotonic", side_effect=[1.0, 1.1, 1.2, 1.5]):
            publisher.push("a" * 10)   # first push: 1.0 s since the epoch start, publishes
            publisher.push("a" * 20)   # 0.1 s and 10 characters since: held back
            publisher.push("a" * 300)  # 280 characters since: publishes
            publisher.push("a" * 301)  # 0.3 s since: publishes
        self.assertEqual(seen, [10, 300, 301])

    def test_loop_detector_runs_every_n_characters_and_raises(self) -> None:
        calls: list[int] = []

        def detector(text: str) -> str | None:
            calls.append(len(text))
            return "loop" if len(text) >= 600 else None

        publisher = StreamPublisher(None, detector, loop_check_every=256)
        publisher.push("a" * 100)
        publisher.push("a" * 300)
        publisher.push("a" * 400)
        with self.assertRaises(deps.DraftStreamLoopError):
            publisher.push("a" * 600)
        self.assertEqual(calls, [300, 600])

    def test_default_checks_every_delta(self) -> None:
        calls: list[int] = []
        publisher = StreamPublisher(None, lambda text: calls.append(len(text)))
        for size in (1, 2, 3):
            publisher.push("a" * size)
        self.assertEqual(calls, [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
