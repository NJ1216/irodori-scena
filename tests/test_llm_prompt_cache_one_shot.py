"""Calls made once for one request send no Anthropic cache breakpoints; calls of a repeated job keep them."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from types import SimpleNamespace

import server.app  # noqa: F401
from server.modules import anthropic_messages
from server.modules.llm_call_setup import UNCACHED_FEATURES, prepare_call
from server.modules.llm_prompt_profile import canonical_prompt_json
from server.modules.runtime_state import DRAFT_LLM_THREAD_CONTEXT

SECTIONS = {"sections": [{"participating_casts": [{"cast": "A", "profile": "誕生日: 4月18日"}]}, {"lines": "L1|こんにちは"}]}
PAYLOAD = {"model": "claude-sonnet-5-5", "messages": [
    {"role": "system", "content": "固定の指示"}, {"role": "user", "content": canonical_prompt_json(SECTIONS)}]}


class OneShotCacheTests(unittest.TestCase):
    def test_without_the_cache_flag_no_block_carries_a_breakpoint(self) -> None:
        body = anthropic_messages.messages_payload(PAYLOAD, cache=False)
        self.assertEqual(body["system"], [{"type": "text", "text": "固定の指示"}])
        self.assertIsInstance(body["messages"][0]["content"], str)
        self.assertNotIn("cache_control", json.dumps(body))

    def test_the_default_keeps_both_breakpoints_and_the_same_text(self) -> None:
        body = anthropic_messages.messages_payload(PAYLOAD)
        self.assertEqual(body["system"][0]["cache_control"], {"type": "ephemeral"})
        blocks = body["messages"][0]["content"]
        self.assertEqual(blocks[0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual("".join(block["text"] for block in blocks), PAYLOAD["messages"][1]["content"])

    def test_outgoing_request_forwards_the_flag_and_leaves_other_endpoints_alone(self) -> None:
        body = json.dumps(PAYLOAD).encode()
        _, sent, _, stream = anthropic_messages.outgoing_request(
            "https://api.anthropic.com/v1/chat/completions", body, {}, cache=False)
        self.assertNotIn("cache_control", sent.decode())
        self.assertIsNotNone(stream)
        local = anthropic_messages.outgoing_request("http://127.0.0.1:1234/v1/chat/completions", body, {}, cache=False)
        self.assertEqual(local[1], body)

    def test_single_request_features_are_uncached_and_repeated_job_features_are_not(self) -> None:
        self.assertEqual(UNCACHED_FEATURES, {"theme-suggestion", "character-profile", "image-prompt", "instruction", "line-assistant"})
        for feature in ("draft-dialogue", "draft-planning", "ai-direction", "ai-direction-tags", "cast-relations",
                        "voice-design", "pronunciation", "script-assistant-dialogue", "cast-context-summary"):
            self.assertNotIn(feature, UNCACHED_FEATURES)

    def test_prepare_call_records_the_decision_for_the_transport(self) -> None:
        request = SimpleNamespace(provider="openai", base_url="https://api.anthropic.com/v1", model="claude-sonnet-5-5", api_key="k")
        for feature, expected in (("theme-suggestion", False), ("draft-dialogue", True)):
            with self.subTest(feature=feature):
                prepare_call(request, system="s", user={"a": 1}, max_tokens=100, temperature=0.3,
                             sampling_policy="creative", feature=feature)
                self.assertIs(DRAFT_LLM_THREAD_CONTEXT.prompt_cache, expected)

    def test_the_per_call_opt_out_applies_to_one_call_of_a_cached_feature(self) -> None:
        request = SimpleNamespace(provider="openai", base_url="https://api.anthropic.com/v1", model="claude-sonnet-5-5", api_key="k")
        for flag, expected in ((False, False), (True, True)):
            with self.subTest(prompt_cache=flag):
                prepare_call(request, system="s", user={"a": 1}, max_tokens=100, temperature=0.3,
                             sampling_policy="creative", feature="draft-dialogue", prompt_cache=flag)
                self.assertIs(DRAFT_LLM_THREAD_CONTEXT.prompt_cache, expected)

    def test_only_the_single_stage_dialogue_contract_opts_out(self) -> None:
        from server.modules.draft_dialogue import _dialogue_contract
        from server.modules.draft_dialogue_prompt import dialogue_expression
        from test_draft_single_stage import _request
        request = _request()
        aliases = {"c1": "A"}
        expression = dialogue_expression(request, aliases)
        for single_stage in (True, False):
            contract = _dialogue_contract(request, expression, cast_alias_by_id=aliases, cast_context=[],
                                          development_ids=["d1"], single_stage=single_stage)
            self.assertIs(contract.prompt_cache, not single_stage)

    def test_the_planning_contract_opts_out(self) -> None:
        # Recorded Anthropic planning calls (2026-12-11) wrote 4,522-4,705 tokens that no dialogue call of the job
        # read: the dialogue calls send another response schema.
        from server.registry import deps
        for tags in (True, False):
            contract = deps.draft_plan_contract({"A"}, tags=tags, cast_names={"A": "彩"})
            self.assertIs(contract.prompt_cache, False)
            request = SimpleNamespace(provider="openai", base_url="https://api.anthropic.com/v1",
                                      model="claude-sonnet-5-5", api_key="k")
            prepare_call(request, system="s", user={"a": 1}, max_tokens=100, temperature=0.3, sampling_policy="creative",
                         feature=contract.name, prompt_cache=contract.prompt_cache)
            self.assertIs(DRAFT_LLM_THREAD_CONTEXT.prompt_cache, False)


if __name__ == "__main__":
    unittest.main()
