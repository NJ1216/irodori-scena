from __future__ import annotations

import scena_test_isolation  # noqa: F401
import os
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.app import DraftRequest, GenerationCancelled, app, openai_json_completion, openai_stream_text_completion
from server.modules import inline_llm_cancellation as inline, llm_registry
from server.modules.ollama_native import NATIVE_FLAG
from server.registry import deps

KEY = "inline_pathcancel01"


def draft_request(provider: str) -> DraftRequest:
    return DraftRequest(provider=provider, base_url="http://127.0.0.1:9999/v1", model="test-model",
                        character_ids=["cast-a"], target_minutes=1, theme="十分な長さのテストテーマです。")


class CancelledMidStream:
    """A response that delivers one chunk, then the user cancels and the closed socket errors."""

    status = 200
    headers = {"content-type": "text/event-stream"}

    def __init__(self, chunk: bytes) -> None:
        self.chunk = chunk

    def __iter__(self):
        yield self.chunk
        inline.request_inline_cancel(KEY)
        raise OSError("socket closed by cancel")

    def read(self, *_args):
        inline.request_inline_cancel(KEY)
        raise OSError("socket closed by cancel")


class InlineCancelPathTests(unittest.TestCase):
    def setUp(self) -> None:
        handoff = patch("server.modules.windows_external_memory._is_windows_local", return_value=False)
        handoff.start()
        self.addCleanup(handoff.stop)
        settings = patch("server.modules.llm_registry.resolve_llm_settings", return_value={})
        settings.start()
        self.addCleanup(settings.stop)

    def _expect_cancelled(self, call, response) -> None:
        with patch("server.modules.common.openai_http_post", return_value=(object(), response)) as post:
            with self.assertRaises(Exception) as raised:
                with inline.inline_llm_cancellation(KEY):
                    call()
        self.assertEqual(getattr(raised.exception, "status_code", None), 409)
        self.assertIsInstance(raised.exception.__cause__, GenerationCancelled, "a cancelled stream was read as a connection failure")
        self.assertEqual(post.call_count, 1, "a cancelled request was sent again")

    def test_openai_stream_cancel_is_a_cancellation(self) -> None:
        self._expect_cancelled(
            lambda: openai_stream_text_completion(draft_request("openai"), system="s", user={}, max_tokens=10),
            CancelledMidStream(b'data: {"choices":[{"delta":{"content":"he"}}]}\n'),
        )

    def test_ollama_native_stream_cancel_is_a_cancellation(self) -> None:
        with patch.dict(os.environ, {NATIVE_FLAG: "1"}):
            self._expect_cancelled(
                lambda: openai_stream_text_completion(draft_request("ollama"), system="s", user={}, max_tokens=10),
                CancelledMidStream(b'{"message":{"content":"he"},"done":false}\n'),
            )

    def test_lmstudio_cancel_is_a_cancellation(self) -> None:
        self._expect_cancelled(
            lambda: openai_json_completion(draft_request("lmstudio"), system="s", user={}, max_tokens=10, return_content=True),
            CancelledMidStream(b""),
        )

    def test_an_early_cancel_expires_and_is_pruned(self) -> None:
        with patch.object(inline.time, "monotonic", return_value=1000.0):
            inline.request_inline_cancel("inline_stalecancel01")
        with patch.object(inline.time, "monotonic", return_value=1000.0 + inline._EARLY_CANCEL_SECONDS + 1):
            with inline.inline_llm_cancellation(KEY):
                pass
        self.assertFalse(inline.inline_cancel_requested("inline_stalecancel01"))


class CancelledUsageHistoryTests(unittest.TestCase):
    """A run the user stopped is not recorded as a failure of the default LLM card."""

    def _suggest_v2(self, complete, headers: dict[str, str]) -> tuple[int, list]:
        recorded: list = []
        outcome: dict = {}
        read_registry = llm_registry.read_llm_registry
        with (
            patch("server.modules.llm_registry.read_llm_registry", side_effect=lambda: {**read_registry(), "defaultCardId": "card"}),
            patch("server.modules.llm_registry_metadata.record_llm_usage", side_effect=lambda *args: recorded.append(args)),
            patch("server.modules.project_repository.read_project", return_value={"characters": []}),
            patch("server.modules.script_assistant_context.prepare_script_assistant_groups", return_value=[{}]),
            patch("server.modules.script_assistant_context.script_assistant_context",
                  return_value={"recentRows": [], "selectedRows": [], "followingRows": []}),
            patch("server.modules.llm_completion_service.complete_records", side_effect=complete),
        ):
            outcome["response"] = TestClient(app).post(
                "/api/lines/assistant/suggest-v2",
                json={"operation": "rewrite", "line_ids": ["l1"], "character_ids": ["cast-1"]}, headers=headers)
        return outcome["response"].status_code, recorded

    def test_cancelled_suggest_v2_answers_409_and_records_no_failure(self) -> None:
        started = threading.Event()

        def complete(*_args, **_kwargs):
            started.set()
            inline.request_inline_cancel(KEY)
            raise deps.connection_failure(OSError("socket closed by cancel"))

        status, recorded = self._suggest_v2(complete, {"X-SCENA-Cancel-Key": KEY})
        self.assertTrue(started.is_set())
        self.assertEqual(status, 409)
        self.assertEqual(recorded, [])

    def test_a_real_failure_is_still_recorded(self) -> None:
        def complete(*_args, **_kwargs):
            raise deps.connection_failure(OSError("refused"))

        status, recorded = self._suggest_v2(complete, {"X-SCENA-Cancel-Key": KEY})
        self.assertEqual(status, 502)
        self.assertEqual([row[2] for row in recorded], [False])


if __name__ == "__main__":
    unittest.main()
