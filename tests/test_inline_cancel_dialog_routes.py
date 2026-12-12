from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.app import app
from server.app_deps import HTTPException
from server.modules import inline_llm_cancellation as inline
from server.registry import deps

KEY = "inline_dialogcancel01"
HEADERS = {"X-SCENA-Cancel-Key": KEY}
RESOLVE = "server.modules.local_llm_runtime.resolve_logical_llm_request"
WRITE = "server.modules.project_repository.write_project"
IMAGE_BODY = {"subject": "リザードマン"}
VOICE_BODY = {"keywords": "穏やかな女性"}


class DialogRoutesAreCancellable(unittest.TestCase):
    """Dismissing the image prompt or voice design dialog stops the LLM call and answers 409 without writing."""

    def setUp(self) -> None:
        self.client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(lambda: inline._CANCELLED.pop(KEY, None))

    def test_voice_design_cancelled_mid_call_answers_409_and_writes_nothing(self) -> None:
        def complete(_request):
            inline.request_inline_cancel(KEY)
            raise HTTPException(status_code=502, detail="closed by cancel")

        with patch(RESOLVE, side_effect=lambda r: r), patch("server.modules.suggestions.suggest_voice_design_completion", side_effect=complete), patch(WRITE) as write:
            response = self.client.post("/api/characters/voice-design-suggestion", json=VOICE_BODY, headers=HEADERS)
        self.assertEqual(response.status_code, 409, response.text)
        write.assert_not_called()

    def test_image_prompt_cancelled_mid_call_answers_409_instead_of_the_plain_tags(self) -> None:
        def convert(*_args, **_kwargs):
            inline.request_inline_cancel(KEY)
            raise deps.connection_failure(OSError("socket closed by cancel"))

        with patch("server.modules.image_prompt_suggestions.convert_custom_fields", side_effect=convert), patch(WRITE) as write:
            response = self.client.post("/api/characters/image-prompt-suggestion", json=IMAGE_BODY, headers=HEADERS)
        self.assertEqual(response.status_code, 409, response.text)
        write.assert_not_called()

    def test_a_cancel_that_arrives_first_stops_both_before_the_llm_is_called(self) -> None:
        inline.request_inline_cancel(KEY)
        with patch("server.modules.suggestions.suggest_voice_design_completion") as voice, patch("server.modules.image_prompt_suggestions.convert_custom_fields") as image, patch(RESOLVE, side_effect=lambda r: r):
            first = self.client.post("/api/characters/voice-design-suggestion", json=VOICE_BODY, headers=HEADERS)
            inline.request_inline_cancel(KEY)
            second = self.client.post("/api/characters/image-prompt-suggestion", json=IMAGE_BODY, headers=HEADERS)
        self.assertEqual((first.status_code, second.status_code), (409, 409))
        voice.assert_not_called()
        image.assert_not_called()

    def test_without_a_cancel_key_a_connection_failure_still_falls_back_to_the_plain_tags(self) -> None:
        with patch("server.modules.image_prompt_suggestions.convert_custom_fields", side_effect=deps.connection_failure(OSError("refused"))):
            response = self.client.post("/api/characters/image-prompt-suggestion", json=IMAGE_BODY)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["ignoredCustomFields"], ["subject"])


if __name__ == "__main__":
    unittest.main()
