from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

import server.app  # noqa: F401  (registers the backend dependencies)
from server.modules import llm_expression_prompts as prompts
from server.registry import deps


class LlmExpressionPromptsOwnershipTest(unittest.TestCase):
    def test_module_owns_the_emoji_prompt_rules(self) -> None:
        for name in ("EMOJI_PERFORMANCE_RULEBOOK", "emoji_annotation_schema", "draft_expression_guidance"):
            self.assertIs(getattr(deps, name), getattr(prompts, name))
        self.assertTrue(prompts.emoji_annotation_schema().endswith(prompts.EMOJI_PERFORMANCE_RULEBOOK))

    def test_direction_protocol_covers_the_emoji_output_sentences(self) -> None:
        protocol = prompts.emoji_direction_protocol()
        self.assertTrue(protocol.startswith("emojiは"))
        self.assertTrue(protocol.endswith("emoji項目を省略する。\n"))

    def test_the_direction_instructions_are_japanese(self) -> None:
        # Owner decision 2026-12-11: instructions are Japanese so the answers follow; only tags and field names stay English.
        from server.modules.ai_direction_prompt import JSON_RECORD_RULE, JSON_STRICT_RECORD_RULE, PIPE_RECORD_RULE
        kinds = frozenset({"expression", "sound", "scope"})
        texts = [prompts.emoji_direction_protocol(), prompts.tag_direction_protocol(True, kinds),
                 prompts.tag_direction_protocol(True), PIPE_RECORD_RULE, JSON_RECORD_RULE, JSON_STRICT_RECORD_RULE]
        for text in texts:
            for english in ("Return ", "Use only", "must omit", "You are", "is optional", "Omit "):
                self.assertNotIn(english, text)
