"""A degenerate oMLX stream in AI direction (DEV 2026-12-11 01:22 JST, Gemma 4 31B, tags job of three lines).

The call streamed for 56 s and was stopped on a whitespace run; the debug record showed 0 received characters and an
empty response file, and the job completed as if the three lines had been directed. These tests replay that shape
through the OpenAI-compatible streaming path used by the built-in runtime.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import server.app  # noqa: F401
from server.app import AiDirectionRequest
from server.modules import llm_completion_service as service
from server.modules.ai_direction_response import _request_response
from server.modules.llm_degeneration import WHITESPACE_RUN_LIMIT
from server.registry import deps

LOGICAL = SimpleNamespace(provider="scena-local", base_url="", model="gemma-4-31b", api_key="")
RESOLVED = SimpleNamespace(provider="openai", base_url="http://127.0.0.1:18080/v1", model="gemma-4-31b", api_key="x")
WHITESPACE = "\n" + " " * (WHITESPACE_RUN_LIMIT + 40)
RECORD = '{"line": "L1", "tags": "gentle@line_start", "rate": "0.9"}'


def _rows(*aliases: str) -> list[dict[str, Any]]:
    return [{"alias": alias, "id": alias, "character_id": "cast-a", "name": "ことは", "text": "悠希さん。……ええ、戻ることができました。",
             "rate": "0.9", "gap": "未設定", "stage": "", "tag_allowed": True, "sound_allowed": True, "scope_allowed": True}
            for alias in aliases]


def _direct(text: str, directory: Path, usage_calls: list[dict[str, Any]] | None = None) -> tuple[str, str]:
    def stream(request: Any, *, on_progress=None, **_: Any) -> tuple[str, None]:
        for end in range(23, len(text) + 23, 23):
            on_progress(text[:end])  # the production progress callback runs the degeneration stop
        return text, None

    overrides = dict(
        resolve_logical_llm_request=lambda r: LOGICAL, resolve_local_llm_request=lambda r: RESOLVED,
        resolve_llm_settings=lambda *a: {}, openai_stream_response=stream,
        resolve_default_llm=lambda: {"provider": "scena-local", "baseUrl": "", "settings": {}},
        prepare_draft_llm_call=lambda *a, **k: k.get("max_tokens", 100),
        validate_external_call_context=lambda **k: None,
        begin_llm_observation=lambda *a, **k: {"startedAt": 0, "model": "m"},
        finish_llm_observation=lambda *a, **k: None, apply_ollama_context=lambda *a, **k: None,
        record_draft_llm_usage=lambda job_id, usage, **k: (usage_calls if usage_calls is not None else []).append(
            {"usage": usage, **k}),
        LLM_DEBUG_ENABLED=True,
    )
    request = AiDirectionRequest(
        base_url="http://127.0.0.1:18080/v1", model="gemma-4-31b", provider="openai", line_ids=["L1"],
        expression_control="tags", emoji_expressions=False, cast_settings={"cast-a": {"tag_expressions": True}},
        tag_expressions=True, sound_tags=True, scope_tags=True,
    )
    originals = {name: getattr(deps, name) for name in overrides}
    for name, value in overrides.items():
        setattr(deps, name, value)
    try:
        with patch.object(service, "_schema_enabled", return_value=True):
            return _request_response(request, _rows("L1", "L2", "L3"), [], [], None, job_id="degenerate-direction",
                                     debug_response_path=directory / "chunk.txt", on_progress=lambda _: None)
    finally:
        for name, value in originals.items():
            setattr(deps, name, value)


def _failure_event(directory: Path) -> dict[str, Any]:
    events = [json.loads(line) for line in (directory / "chunk.events.jsonl").read_text(encoding="utf-8").splitlines()]
    return next(event for event in events if event["event"] == "request_failed")


class DegenerateDirectionStreamTests(unittest.TestCase):
    def test_a_whitespace_only_stream_fails_the_chunk_instead_of_completing_with_no_proposals(self) -> None:
        for prefix in ("", '{"records": ['):
            with self.subTest(prefix=prefix), tempfile.TemporaryDirectory() as directory:
                with self.assertRaises(deps.TransportFailure) as raised:
                    _direct(prefix + WHITESPACE, Path(directory))
                self.assertEqual(raised.exception.category, "invalid_response")

    def test_the_debug_record_keeps_what_was_streamed_before_the_whitespace_run(self) -> None:
        prefix = '{"records": ['
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaises(deps.TransportFailure):
                _direct(prefix + WHITESPACE, path)
            self.assertEqual((path / "chunk.txt").read_text(encoding="utf-8"), prefix)
            failure = _failure_event(path)
            self.assertEqual(failure["errorType"], "StreamDegenerationStop")
            self.assertEqual(failure["reason"], "whitespace_run")
            self.assertEqual(failure["receivedCharacters"], len(prefix))

    def test_records_written_before_the_whitespace_run_are_kept(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            projected, _ = _direct('{"records": [' + RECORD + "," + WHITESPACE, Path(directory))
        self.assertEqual(projected, "L1|tags=gentle@line_start|rate=0.9")

    def test_a_stopped_call_whose_kept_record_is_used_is_counted_from_estimates(self) -> None:
        # ai_job_2893d7deb4c4 (oMLX gemma-4-31b, DEV 2026-12-11 01:42 JST): 85 characters, then a whitespace run. The
        # partial record directed L1 and the job completed, but the call was booked as failed and showed 0 / 0 tokens.
        kept = '{"records": [{"line": "L1", "tags": "delighted@戻ることができました", "base": "gentle", "rate":'
        calls: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory() as directory:
            projected, _ = _direct(kept + WHITESPACE, Path(directory), calls)
        self.assertEqual(projected, "L1|tags=delighted@戻ることができました|base=gentle")
        self.assertEqual(len(calls), 1)
        self.assertFalse(calls[0]["failed"])
        self.assertEqual(calls[0]["output_text"], kept)
        self.assertGreater(calls[0]["input_estimate"], 0)


if __name__ == "__main__":
    unittest.main()
