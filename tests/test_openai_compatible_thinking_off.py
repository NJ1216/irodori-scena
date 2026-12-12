from __future__ import annotations

import scena_test_isolation  # noqa: F401
import io
import json
import threading
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import server.app  # noqa: F401
from server.modules import llm_model_tests, llm_official_endpoints, llm_transport
from server.modules.llm_call_setup import completion_options

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "openai-compatible-thinking-exhausted.json"
GENERIC = "http://127.0.0.1:8080/v1"
GEMMA = "gemma-4-26B-A4B-it-Q4_0.gguf"
OFF = {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}


def _request(base_url: str = GENERIC, model: str = GEMMA, provider: str = "openai") -> SimpleNamespace:
    return SimpleNamespace(provider=provider, base_url=base_url, model=model, api_key="")


def _options(request: SimpleNamespace, settings: dict) -> dict:
    with patch("server.modules.llm_registry.resolve_llm_settings", return_value=settings):
        return completion_options(request)


class OpenAiCompatibleThinkingOffTests(unittest.TestCase):
    def test_recorded_failure_spent_the_whole_budget_on_thinking_and_now_gets_a_control(self) -> None:
        recorded = json.loads(FIXTURE.read_text("utf-8"))
        self.assertEqual(recorded["completionTokens"], recorded["maxTokens"])
        self.assertEqual(recorded["text"], "")
        self.assertEqual(_options(_request(provider=recorded["provider"]), {}), OFF)

    def test_connection_test_sends_the_same_controls_and_retries_without_a_rejected_field(self) -> None:
        selected = {"provider": "openai", "baseUrl": GENERIC, "model": "m", "apiKey": "", "settings": {}}
        reject = urllib.error.HTTPError(GENERIC, 400, "bad", {}, io.BytesIO(
            json.dumps({"error": {"message": "unknown field chat_template_kwargs"}}).encode()))
        ok = MagicMock()
        ok.__enter__.return_value.read.return_value = b'{"choices":[{"message":{"content":"ok"}}]}'
        ok.read.return_value = ok.__enter__.return_value.read.return_value
        sent: list[dict] = []

        def opening(call, timeout=0):
            sent.append(json.loads(call.data))
            if len(sent) == 1:
                raise reject
            return ok

        with patch("server.modules.llm_model_tests.urllib.request.urlopen", side_effect=opening):
            self.assertEqual(llm_model_tests._completion(selected, threading.Event()), "ok")
        self.assertEqual(sent[0]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(sent[0]["reasoning_effort"], "none")
        self.assertNotIn("chat_template_kwargs", sent[1])
        self.assertEqual(sent[1]["reasoning_effort"], "none")
        sent.clear()
        with patch("server.modules.llm_model_tests.urllib.request.urlopen",
                   side_effect=lambda call, timeout=0: (sent.append(json.loads(call.data)), ok)[1]):
            llm_model_tests._completion({**selected, "model": "m2", "settings": {"thinking": True}}, threading.Event())
        self.assertNotIn("chat_template_kwargs", sent[0])
        self.assertNotIn("reasoning_effort", sent[0])

    def test_thinking_off_or_unset_sends_the_no_thinking_controls(self) -> None:
        self.assertEqual(_options(_request(), {"thinking": False}), OFF)
        self.assertEqual(_options(_request(), {}), OFF)

    def test_thinking_on_sends_nothing(self) -> None:
        self.assertEqual(_options(_request(), {"thinking": True}), {})

    def test_official_endpoints_are_unchanged(self) -> None:
        for base_url, model in (("https://api.openai.com/v1", "gpt-5.2"),
                                ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3-flash")):
            with self.subTest(base_url=base_url):
                self.assertEqual(_options(_request(base_url, model), {}), {})
        self.assertEqual(_options(_request("https://api.anthropic.com/v1", "claude-sonnet-5-5"), {}),
                         {"reasoning_effort": "none"})

    def test_other_providers_are_unchanged(self) -> None:
        self.assertEqual(_options(_request(provider="lmstudio"), {}), {})
        self.assertEqual(_options(_request(provider="ollama"), {}), {"reasoning_effort": "none"})

    def test_a_coded_rejection_drops_only_the_named_field_once(self) -> None:
        request = _request(model="strict-a")
        payload = {"max_tokens": 9, **OFF}
        detail = json.dumps({"error": {"param": "chat_template_kwargs", "code": "unsupported_parameter"}})
        self.assertTrue(llm_official_endpoints.adapt_rejected_parameter(request, payload, 400, detail))
        self.assertEqual(payload, {"max_tokens": 9, "reasoning_effort": "none"})
        later = llm_official_endpoints.prepare_official_payload(request, {"max_tokens": 9, **OFF})
        self.assertNotIn("chat_template_kwargs", later)
        self.assertIn("reasoning_effort", later)

    def test_a_plain_message_rejection_names_the_field_and_is_retried_without_it(self) -> None:
        request = _request(model="strict-b")
        bodies = [json.dumps({"error": {"message": "Unknown field: reasoning_effort", "type": "invalid_request_error"}}),
                  json.dumps({"error": "extra field chat_template_kwargs not permitted"})]
        responses = [Mock(status=400, headers={}, read=Mock(return_value=body.encode())) for body in bodies]
        responses.append(Mock(status=200, headers={}, read=Mock(return_value=b'{"choices":[{"message":{"content":"ok"}}]}')))
        sent: list[dict] = []

        def post(endpoint, body, headers, should_cancel):
            sent.append(json.loads(body))
            return object(), responses[len(sent) - 1]

        with (patch("server.modules.common.openai_http_post", side_effect=post),
              patch("server.modules.common.close_openai_http_post"),
              patch.object(llm_transport, "before_attempt")):
            result = llm_transport.openai_nonstream_payload(
                request, f"{GENERIC}/chat/completions", {"model": "strict-b", "max_tokens": 9, **OFF}, None)
        self.assertEqual(result["choices"][0]["message"]["content"], "ok")
        self.assertEqual(set(sent[0]) & {"reasoning_effort", "chat_template_kwargs"}, set(OFF))
        self.assertNotIn("reasoning_effort", sent[1])
        self.assertIn("chat_template_kwargs", sent[1])
        self.assertEqual(set(sent[2]) & {"reasoning_effort", "chat_template_kwargs"}, set())

    def test_unrelated_rejections_are_not_adapted(self) -> None:
        request = _request()
        payload = {"max_tokens": 9, **OFF}
        for detail in ('{"error": {"message": "context too long"}}', '{"error": "bad"}', "nope"):
            self.assertFalse(llm_official_endpoints.adapt_rejected_parameter(request, payload, 400, detail))
        self.assertFalse(llm_official_endpoints.adapt_rejected_parameter(
            request, payload, 500, '{"error": {"message": "reasoning_effort"}}'))
        self.assertEqual(payload, {"max_tokens": 9, **OFF})


if __name__ == "__main__":
    unittest.main()
