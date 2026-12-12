from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import anthropic_messages
from server.modules.llm_call_setup import ANTHROPIC_THINKING_HEADROOM, PreparedCall, apply_call_options

ANTHROPIC = "https://api.anthropic.com/v1"


def _wire(model: str, effort: str | None) -> dict:
    payload = {"model": model, "max_tokens": 900, "messages": [{"role": "user", "content": "x"}]}
    if effort:
        payload["reasoning_effort"] = effort
    return anthropic_messages.messages_payload(payload)


class ThinkingOnTheWireTests(unittest.TestCase):
    def test_sonnet_5_5_with_thinking_off_sends_between_tools_at_low_effort(self) -> None:
        body = _wire("claude-sonnet-5-5", "none")
        self.assertEqual(body["thinking"], {"type": "between_tools"})
        self.assertEqual(body["output_config"], {"effort": "low"})

    def test_sonnet_5_5_with_thinking_on_keeps_adaptive_thinking_at_the_requested_effort(self) -> None:
        body = _wire("claude-sonnet-5-5", "medium")
        self.assertNotIn("thinking", body)
        self.assertEqual(body["output_config"], {"effort": "medium"})

    def test_each_model_gets_its_documented_thinking_off_value(self) -> None:
        # claude-api model-migration.md: Sonnet 5.5 "send "thinking": {"type": "between_tools"} instead of {"type": "disabled"}";
        # Opus 5 "thinking: {type: "disabled"} is accepted at effort high or below"; Sonnet 5 "To turn thinking off entirely,
        # set thinking: {type: "disabled"}"; Haiku 5.5 "thinking: {"type": "disabled"} works at effort low, medium, and high".
        # Opus 4.7+/4.8, Sonnet 4.6 and Haiku 4.5 do not think by default, so they get no field.
        expected = {
            "claude-sonnet-5-5": {"type": "between_tools"}, "claude-opus-5": {"type": "disabled"},
            "claude-sonnet-5": {"type": "disabled"}, "claude-haiku-5-5": {"type": "disabled"},
            "claude-opus-4-8": None, "claude-opus-4-7": None, "claude-sonnet-4-6": None, "claude-haiku-4-5": None,
            "claude-opus-5-5": None, "claude-fable-5-2": None, "claude-mythos-5-2": None,
        }
        for model, value in expected.items():
            with self.subTest(model=model):
                self.assertEqual(_wire(model, "none").get("thinking"), value)
                if value is not None:
                    self.assertEqual(_wire(model, "none")["output_config"], {"effort": "low"})

    def test_always_on_models_are_recognised(self) -> None:
        # model-migration.md: Opus 5.5 "thinking is always on: disabled ... return a 400"; Fable "Thinking is always on".
        for model in ("claude-opus-5-5", "claude-fable-5", "claude-fable-5-2", "claude-mythos-5-1"):
            self.assertTrue(anthropic_messages.thinking_always_on(model), model)
        for model in ("claude-opus-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-4-8"):
            self.assertFalse(anthropic_messages.thinking_always_on(model), model)

    def test_a_call_without_an_effort_request_has_no_thinking_field(self) -> None:
        self.assertNotIn("thinking", _wire("claude-sonnet-5-5", None))


class CardThinkingOptionsTests(unittest.TestCase):
    def apply(self, base_url: str, provider: str, thinking: bool, model: str = "claude-sonnet-5-5", planned: int = 1500) -> dict:
        logical = SimpleNamespace(provider=provider, base_url=base_url, model=model)
        call = PreparedCall(logical, logical, planned, {})
        payload = {"max_tokens": planned}
        with patch("server.modules.llm_registry.resolve_llm_settings", return_value={"thinking": thinking}):
            apply_call_options(payload, call, None)
        return payload

    def test_thinking_on_asks_for_modest_effort_and_leaves_room_in_max_tokens(self) -> None:
        payload = self.apply(ANTHROPIC, "openai", True)
        self.assertEqual(payload["reasoning_effort"], "medium")
        self.assertEqual(payload["max_tokens"], 1500 + ANTHROPIC_THINKING_HEADROOM)

    def test_thinking_off_marks_thinking_off_and_keeps_the_token_limit(self) -> None:
        payload = self.apply(ANTHROPIC, "openai", False)
        self.assertEqual(payload["reasoning_effort"], "none")
        self.assertEqual(payload["max_tokens"], 1500)

    def test_headroom_never_exceeds_the_model_output_limit(self) -> None:
        # The request stays valid: the planned output is kept and only the headroom is cut at the catalog limit.
        for model, limit in (("claude-haiku-4-5", 64000), ("claude-sonnet-5-5", 128000)):
            with self.subTest(model=model):
                self.assertEqual(self.apply(ANTHROPIC, "openai", True, model, limit - 100)["max_tokens"], limit)
                self.assertEqual(self.apply(ANTHROPIC, "openai", True, model, limit - 20000)["max_tokens"],
                                 limit - 20000 + ANTHROPIC_THINKING_HEADROOM)
                self.assertEqual(self.apply(ANTHROPIC, "openai", True, model, limit)["max_tokens"], limit)

    def test_always_on_models_get_headroom_even_when_the_card_turns_thinking_off(self) -> None:
        for model in ("claude-opus-5-5", "claude-fable-5-2"):
            with self.subTest(model=model):
                self.assertEqual(self.apply(ANTHROPIC, "openai", False, model)["max_tokens"], 1500 + ANTHROPIC_THINKING_HEADROOM)
                self.assertEqual(self.apply(ANTHROPIC, "openai", False, model, 127000)["max_tokens"], 128000)

    def test_models_that_can_turn_thinking_off_keep_the_planned_limit(self) -> None:
        for model in ("claude-sonnet-5-5", "claude-sonnet-5", "claude-opus-5", "claude-haiku-5-5", "claude-haiku-4-5"):
            with self.subTest(model=model):
                self.assertEqual(self.apply(ANTHROPIC, "openai", False, model)["max_tokens"], 1500)

    def test_other_openai_compatible_endpoints_are_untouched(self) -> None:
        payload = self.apply("https://api.openai.com/v1", "openai", True)
        self.assertNotIn("reasoning_effort", payload)
        self.assertEqual(payload["max_tokens"], 1500)


if __name__ == "__main__":
    unittest.main()
