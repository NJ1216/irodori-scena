from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import server.app  # noqa: F401
from server.registry import deps
from server.modules import llm_completion_service as service

CARD = {"temperature": 0.3, "topK": 20, "minP": 0.05, "thinking": False}
LOGICAL = SimpleNamespace(provider="scena-local", base_url="", model="gemma-4-31b", api_key="")
RESOLVED = SimpleNamespace(provider="openai", base_url="http://127.0.0.1:18080/v1", model="gemma-4-31b", api_key="x")
CONTENT = '{"records":[{"field":"instruction","value":"x"}]}'


def _settings(provider, base_url, model):
    return CARD if provider == "scena-local" else {}


class StructuredNonStreamOptionsTests(unittest.TestCase):
    def run_both(self) -> dict[str, dict]:
        sent: dict[str, dict] = {}
        events: list[str] = []

        def nonstream(request, endpoint, payload, should_cancel):
            sent["nonstream"] = dict(payload)
            return {"choices": [{"message": {"content": CONTENT}, "finish_reason": "stop"}]}

        def stream(request, *, endpoint, payload, **kwargs):
            sent["stream"] = dict(payload)
            return CONTENT, 10

        def begin(*args, **kwargs):
            events.append("begin")
            return {"startedAt": 0, "model": "m"}

        def finish(*args, **kwargs):
            events.append("finish")

        overrides = dict(
            resolve_logical_llm_request=lambda r: LOGICAL, resolve_local_llm_request=lambda r: RESOLVED,
            resolve_llm_settings=_settings,
            resolve_default_llm=lambda: {"provider": "scena-local", "baseUrl": "", "settings": CARD},
            openai_nonstream_payload=nonstream, openai_stream_response=stream,
            prepare_draft_llm_call=lambda *a, **k: k.get("max_tokens", 100),
            validate_external_call_context=lambda **k: None,
            begin_llm_observation=begin, finish_llm_observation=finish,
            apply_ollama_context=lambda *a, **k: None,
        )
        originals = {name: getattr(deps, name) for name in overrides}
        for name, value in overrides.items():
            setattr(deps, name, value)
        try:
            with patch.object(service, "_schema_enabled", return_value=True):
                for streamed in (False, True):
                    deps.complete_records(LOGICAL, contract=deps.instruction_contract(), system="S", user={"a": 1},
                                          max_tokens=100, temperature=0.7, stream=streamed)
        finally:
            for name, value in originals.items():
                setattr(deps, name, value)
        sent["events"] = events
        return sent

    def test_non_streaming_structured_call_uses_the_same_card_options_as_streaming(self) -> None:
        sent = self.run_both()
        for key in ("temperature", "top_k", "min_p", "reasoning_effort"):
            with self.subTest(key=key):
                self.assertEqual(sent["nonstream"].get(key), sent["stream"].get(key))
        self.assertEqual(sent["nonstream"]["temperature"], 0.3)
        self.assertEqual(sent["nonstream"]["top_k"], 20)
        self.assertEqual(sent["nonstream"]["reasoning_effort"], "none")

    def test_non_streaming_structured_call_records_prompt_metrics(self) -> None:
        self.assertEqual(self.run_both()["events"].count("begin"), 2)
        self.assertEqual(self.run_both()["events"].count("finish"), 2)


if __name__ == "__main__":
    unittest.main()
