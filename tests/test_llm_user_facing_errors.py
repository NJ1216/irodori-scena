from __future__ import annotations

import scena_test_isolation  # noqa: F401
import contextlib
import io
import unittest
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

import server.app  # noqa: F401
from fastapi import HTTPException
from server.registry import deps
from server.modules import lmstudio_native, llm_client
from server.modules.llm_transport import TransportFailure, user_facing_message

RAW = "Connection refused to http://10.0.0.5:1234 SECRET-BODY-12345"
LM = SimpleNamespace(provider="lmstudio", base_url="http://127.0.0.1:1234/v1", model="m", api_key="")


def _raise(*args, **kwargs):
    raise RuntimeError(RAW)


def _contains_ascii_words(text: str) -> bool:
    return any(len(word) > 3 and word.isascii() and word.isalpha() for word in text.replace("/", " ").split())


@contextlib.contextmanager
def replaced(**items):
    originals = {name: getattr(deps, name) for name in items}
    for name, value in items.items():
        setattr(deps, name, value)
    try:
        yield
    finally:
        for name, value in originals.items():
            setattr(deps, name, value)


class UserFacingMessageTests(unittest.TestCase):
    def test_transport_failures_and_japanese_messages_pass_through(self) -> None:
        self.assertEqual(user_facing_message(TransportFailure("connection", "connect")), "LLMへ接続できません。")
        self.assertEqual(user_facing_message(RuntimeError("LM Studio の接続先は HTTP または HTTPS URL にしてください。")),
                         "LM Studio の接続先は HTTP または HTTPS URL にしてください。")

    def test_raw_english_errors_become_the_generic_japanese_message_and_are_logged(self) -> None:
        with self.assertLogs("server.modules.llm_transport", level="WARNING") as logs:
            message = user_facing_message(RuntimeError(RAW))
        self.assertEqual(message, str(TransportFailure("other", "response")))
        self.assertNotIn("SECRET-BODY", message)
        self.assertIn("Connection refused", "\n".join(logs.output))


class ProducerMessageTests(unittest.TestCase):
    def test_lmstudio_http_error_hides_the_provider_body(self) -> None:
        with self.assertRaises(RuntimeError) as caught, self.assertLogs("server.modules.llm_transport", level="WARNING"):
            lmstudio_native._raise_native_http_error(500, "SECRET-BODY-12345 model crashed")
        self.assertNotIn("SECRET-BODY", str(caught.exception))
        self.assertFalse(_contains_ascii_words(str(caught.exception)))

    def test_lmstudio_native_required_error_hides_the_response_body(self) -> None:
        self.assertNotIn("SECRET-BODY", str(lmstudio_native._native_error("SECRET-BODY-12345")))

    def test_lmstudio_model_list_errors_hide_the_provider_body(self) -> None:
        error = urllib.error.HTTPError("http://x", 500, "bad", {}, io.BytesIO(b"SECRET-BODY-12345"))
        with patch("urllib.request.urlopen", side_effect=error), self.assertRaises(RuntimeError) as caught, \
                self.assertLogs("server.modules.llm_transport", level="WARNING"):
            lmstudio_native._native_json_request("http://x/models", headers={})
        self.assertNotIn("SECRET-BODY", str(caught.exception))
        with patch("urllib.request.urlopen", side_effect=OSError(RAW)), self.assertRaises(RuntimeError) as caught:
            lmstudio_native._native_json_request("http://x/models", headers={})
        self.assertNotIn("Connection refused", str(caught.exception))

    def test_model_list_errors_hide_the_provider_body(self) -> None:
        error = urllib.error.HTTPError("http://x", 500, "bad", {}, io.BytesIO(b"SECRET-BODY-12345"))
        with patch("urllib.request.urlopen", side_effect=error), self.assertRaises(HTTPException) as caught, \
                self.assertLogs("server.modules.llm_transport", level="WARNING"):
            llm_client._fetch_model_page("http://x/models", {})
        self.assertNotIn("SECRET-BODY", str(caught.exception.detail))
        with patch("urllib.request.urlopen", side_effect=OSError(RAW)), self.assertRaises(HTTPException) as caught:
            llm_client._fetch_model_page("http://x/models", {})
        self.assertNotIn("Connection refused", str(caught.exception.detail))
        self.assertFalse(_contains_ascii_words(str(caught.exception.detail)))


class RouteMessageTests(unittest.TestCase):
    def test_voice_design_shows_only_japanese_text_for_a_raw_runtime_error(self) -> None:
        from server.modules import suggestions
        request = deps.VoiceDesignSuggestionRequest(keywords="明るい声")
        with replaced(complete_records=_raise), \
                self.assertLogs("server.modules.llm_transport", level="WARNING"), \
                self.assertRaises(HTTPException) as caught:
            suggestions.suggest_voice_design_completion(request)
        self.assertNotIn("Connection refused", str(caught.exception.detail))
        self.assertFalse(_contains_ascii_words(str(caught.exception.detail)))

    def test_voice_design_without_usable_records_uses_the_existing_japanese_message(self) -> None:
        from server.modules import suggestions
        request = deps.VoiceDesignSuggestionRequest(keywords="明るい声")
        empty = SimpleNamespace(records=(), mode="schema", raw_response="", transport=SimpleNamespace(partial=False))
        with replaced(complete_records=lambda *a, **k: empty), self.assertRaises(HTTPException) as caught:
            suggestions.suggest_voice_design_completion(request)
        self.assertFalse(_contains_ascii_words(str(caught.exception.detail)))


if __name__ == "__main__":
    unittest.main()
