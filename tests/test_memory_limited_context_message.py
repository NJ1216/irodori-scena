"""A ceiling lowered by the free-memory estimate says so; a card or model limit keeps the card wording."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import importlib
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from server import app as _app  # noqa: F401
from server.modules import draft_capability
from server.modules.context_limit_messages import CARD_LIMIT_MESSAGE, MEMORY_LIMIT_MESSAGE
from server.modules.draft_capability_profiles import ProfileInputs
from server.modules.draft_direction_capability import build_direction_capability_profile_impl
from server.registry import deps

THEME_INPUT = 3168
LOGICAL = SimpleNamespace(provider="scena-local", model="m", base_url="")


def owner_patch(name, **kwargs):
    """Patch a registry dependency in the module that owns it (the registry resolves live)."""
    return patch.object(importlib.import_module(deps._owners[name]), name, **kwargs)


def _local_profile(model_limit, card_limit, machine_limit):
    inputs = ProfileInputs("scena-local", THEME_INPUT, 835, False, 128.0, "Mac")
    with patch.object(draft_capability.sys, "platform", "darwin"):
        return draft_capability._local_profile(
            LOGICAL, inputs, (model_limit, card_limit, None, None, machine_limit), None)


def _direction_profile(model_limit, card_limit, machine_limit):
    runtime = SimpleNamespace(
        local_memory_gib=lambda: 128.0, target_context_for_memory=lambda _gib: 32768,
        configured_model_limit=lambda item: card_limit if item.get("settings") else model_limit,
        machine_context_ceiling=lambda *_args: machine_limit,
        direction_chunk_size_for_context=lambda _context: 5)
    with (
        owner_patch("resolve_logical_llm_request", return_value=LOGICAL),
        owner_patch("resolve_default_llm", return_value={"model": "m", "settings": {"a": 1}}),
        owner_patch("direction_runtime_evidence", return_value=None),
        owner_patch("validated_direction_chunk", return_value=5),
        patch.object(draft_capability.sys, "platform", "darwin"),
    ):
        return build_direction_capability_profile_impl(SimpleNamespace(), runtime)


class MemoryLimitedMessageTests(unittest.TestCase):
    def test_draft_memory_limited_uses_the_memory_text(self) -> None:
        with self.assertRaises(RuntimeError) as caught:
            _local_profile(1_048_576, 1_048_576, 4096)
        self.assertEqual(str(caught.exception), MEMORY_LIMIT_MESSAGE)

    def test_draft_card_limited_keeps_the_card_text(self) -> None:
        with self.assertRaises(RuntimeError) as caught:
            _local_profile(1_048_576, 4096, 65536)
        self.assertEqual(str(caught.exception), CARD_LIMIT_MESSAGE)

    def test_draft_equal_card_and_memory_limits_keep_the_card_text(self) -> None:
        with self.assertRaises(RuntimeError) as caught:
            _local_profile(1_048_576, 4096, 4096)
        self.assertEqual(str(caught.exception), CARD_LIMIT_MESSAGE)

    def test_draft_profile_records_the_cause_as_data(self) -> None:
        self.assertIs(_local_profile(1_048_576, 1_048_576, 32768)["memoryLimited"], True)
        self.assertIs(_local_profile(1_048_576, 16384, 32768)["memoryLimited"], False)

    def test_direction_profile_records_the_cause_as_data(self) -> None:
        self.assertIs(_direction_profile(1_048_576, 1_048_576, 4096)["memoryLimited"], True)
        self.assertIs(_direction_profile(1_048_576, 4096, 8192)["memoryLimited"], False)
        self.assertIs(_direction_profile(8192, 1_048_576, 65536)["memoryLimited"], False)

    def _prepare(self, memory_limited: bool) -> None:
        profile = {"provider": "scena-local", "contextCeiling": 4096, "effectiveContext": 4096,
                   "memoryLimited": memory_limited}
        with patch.object(draft_capability, "active_draft_capability_profile", return_value=profile):
            draft_capability.prepare_draft_llm_call(
                SimpleNamespace(provider="scena-local"), system="s" * 12000, user={"x": "y" * 12000},
                max_tokens=1024, feature="theme-suggestion")

    def test_theme_suggestion_call_that_cannot_fit_names_memory_only_when_memory_limited(self) -> None:
        with self.assertRaises(RuntimeError) as memory:
            self._prepare(True)
        self.assertEqual(str(memory.exception), MEMORY_LIMIT_MESSAGE)
        with self.assertRaises(RuntimeError) as card:
            self._prepare(False)
        self.assertNotEqual(str(card.exception), MEMORY_LIMIT_MESSAGE)

    def test_single_call_selection_uses_the_profile_cause(self) -> None:
        for flag, expected in ((True, MEMORY_LIMIT_MESSAGE), (False, None)):
            profile = {"contextCeiling": 4096, "memoryLimited": flag}
            with (
                patch.object(draft_capability, "build_direction_capability_profile", return_value=profile),
                owner_patch("resolve_logical_llm_request", return_value=LOGICAL),
                patch.object(draft_capability, "tokens_per_character", return_value=1.0),
                self.assertRaises(RuntimeError) as caught,
            ):
                draft_capability.select_call_context(
                    SimpleNamespace(), system="s" * 9000, user={"x": "y" * 9000}, max_tokens=1024)
            if expected:
                self.assertEqual(str(caught.exception), expected)
            else:
                self.assertNotEqual(str(caught.exception), MEMORY_LIMIT_MESSAGE)


if __name__ == "__main__":
    unittest.main()
