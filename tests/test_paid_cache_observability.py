"""Paid-provider prompt-cache observability and job-constant request parts (AI direction tag kinds, cast relations,
LM Studio context_length, scena-local stream usage)."""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import AiDirectionRequest, DraftRequest
from server.modules.ai_direction_prompt import active_tag_kinds, build_direction_prompt
from server.modules.ai_direction_response import _request_response
from server.modules.anthropic_messages import MessagesResponse, openai_completion
from server.modules.direction_fields import validated_direction_patch
from server.modules.llm_response_reading import extract_usage_metrics
from server.modules.lmstudio_native import lmstudio_context_length
from server.modules.profile_relation_resolver import relation_record_contract, resolve_relation_records
from server.registry import deps
from test_llm_prompt_cache import CAST_CONTEXT, _Connection

USAGE = {"input_tokens": 5, "cache_creation_input_tokens": 700, "cache_read_input_tokens": 300}


class _Raw:
    status = 200
    headers = {"content-type": "text/event-stream"}

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self._lines = [("data: " + json.dumps(event) + "\n").encode() for event in events]

    def __iter__(self):
        return iter(self._lines)


class AnthropicUsageTests(unittest.TestCase):
    def test_cache_writes_and_reads_are_reported_separately_and_the_prompt_total_is_unchanged(self) -> None:
        completion = openai_completion({"content": [{"type": "text", "text": "x"}], "stop_reason": "end_turn",
                                        "usage": {**USAGE, "output_tokens": 9}})
        self.assertEqual(extract_usage_metrics(completion), {
            "promptTokens": 1005, "completionTokens": 9, "cachedTokens": 300, "cacheWriteTokens": 700, "totalTokens": 1014})

    def test_a_stream_reports_the_same_split(self) -> None:
        raw = _Raw([{"type": "message_start", "message": {"usage": USAGE}},
                    {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 9}},
                    {"type": "message_stop"}])
        lines = [line.decode() for line in MessagesResponse(raw, stream=True) if line]
        final = [json.loads(line[5:]) for line in lines if line.startswith("data: {") and '"usage"' in line][-1]
        metrics = extract_usage_metrics(final)
        self.assertEqual((metrics["cachedTokens"], metrics["cacheWriteTokens"], metrics["promptTokens"]), (300, 700, 1005))

    def test_openai_style_usage_keeps_cached_tokens_and_invents_no_write_count(self) -> None:
        metrics = extract_usage_metrics({"usage": {"prompt_tokens": 2048, "completion_tokens": 10, "total_tokens": 2058,
                                                   "prompt_tokens_details": {"cached_tokens": 1920}}})
        self.assertEqual(metrics["cachedTokens"], 1920)
        self.assertNotIn("cacheWriteTokens", metrics)


def _direction_request() -> AiDirectionRequest:
    settings = {"cast-a": {"tag_expressions": True}, "cast-b": {"tag_expressions": False}}
    return AiDirectionRequest(
        base_url="https://api.anthropic.com/v1", model="claude-sonnet-5-5", provider="openai", api_key="k",
        line_ids=["a"], expression_control="tags", cast_settings=settings, tag_expressions=True,
        sound_tags=True, scope_tags=True)


def _row(alias: str, cast: str, *, sound: bool, scope: bool) -> dict[str, Any]:
    return {"alias": alias, "id": alias, "character_id": cast, "name": cast, "text": f"台詞{alias}です。", "rate": "未設定",
            "gap": "未設定", "stage": "", "tag_allowed": sound, "sound_allowed": sound, "scope_allowed": scope}


MIXED = [_row("L1", "cast-a", sound=True, scope=True), _row("L2", "cast-a", sound=True, scope=True),
         _row("L3", "cast-b", sound=False, scope=False), _row("L4", "cast-b", sound=False, scope=False)]


def _send(rows: list[dict[str, Any]], kinds: frozenset[str] | None) -> dict[str, Any]:
    _Connection.sent = []
    with tempfile.TemporaryDirectory() as directory, patch("http.client.HTTPSConnection", _Connection), \
            patch("server.modules.llm_completion_service._schema_enabled", return_value=True):
        _request_response(_direction_request(), rows, [], [], CAST_CONTEXT, job_id="kinds-test",
                          debug_response_path=Path(directory) / "chunk.txt", on_progress=lambda _: None, tag_kinds=kinds)
    return [body for body in _Connection.sent if "system" in body][-1]


class JobConstantTagKindsTests(unittest.TestCase):
    def test_chunks_with_different_cast_permissions_send_one_system_when_the_job_kinds_are_given(self) -> None:
        self.assertNotEqual(build_direction_prompt(_direction_request(), MIXED[:2], [], [], [])[0],
                            build_direction_prompt(_direction_request(), MIXED[2:], [], [], [])[0])
        job = active_tag_kinds(MIXED)
        first, second = _send(MIXED[:2], job), _send(MIXED[2:], job)
        self.assertEqual(first["system"], second["system"])
        self.assertEqual(first["output_config"], second["output_config"])
        self.assertEqual(first["messages"][0]["content"][0], second["messages"][0]["content"][0])
        text = first["system"][0]["text"]
        for marker in ("話し方タグ（", "音タグ（", "範囲タグ（"):
            self.assertIn(marker, text)

    def test_a_row_that_may_not_use_a_kind_still_carries_its_own_marker_and_the_kind_is_dropped_per_record(self) -> None:
        _, user = build_direction_prompt(_direction_request(), MIXED[2:], [], [], [], tag_kinds=active_tag_kinds(MIXED))
        self.assertIn("音タグ=禁止", json.dumps(user, ensure_ascii=False))
        request = _direction_request()
        tags = {"tags": "calm@line_start;soft exhale@line_end"}
        denied = validated_direction_patch(request, {**MIXED[2], "baseDelivery": None}, tags, set(), character_id="cast-b")
        self.assertEqual(denied, {})
        allowed = validated_direction_patch(request, {**MIXED[0], "baseDelivery": None}, tags, set(), character_id="cast-a")
        self.assertIn("[soft exhale]", allowed["text"])


class RelationSchemaTests(unittest.TestCase):
    def test_every_chunk_sends_the_same_schema_and_only_its_own_targets_are_valid(self) -> None:
        one = relation_record_contract([{"id": "t1"}, {"id": "t2"}], {})
        other = relation_record_contract([{"id": "t7"}], {})
        self.assertEqual(one.response_schema, other.response_schema)
        self.assertEqual(one.transport_schema(True), other.transport_schema(True))
        self.assertNotIn("enum", one.schema["properties"]["target"])
        self.assertNotIn("enum", one.schema["properties"]["candidate"])
        self.assertNotIn("enum", one.schema["properties"]["honorific"])
        # The prompt shows chunk-local short IDs (T1, T2) since 2026-12-11; the internal IDs stay accepted too.
        self.assertEqual(one.aliases, frozenset({"t1", "t2", "T1", "T2"}))

    def test_an_unknown_candidate_is_rejected_alone_and_its_sibling_fields_are_kept(self) -> None:
        targets = [{"id": "t1", "missing_relation_fields": ["relationship", "address"]}]
        registries = {"t1": {"candidates": [], "honorifics": {}}}
        record = {"target": "t1", "relationship": "幼なじみ", "candidate": "nope", "custom": None, "honorific": "x",
                  "basis": "name"}
        accepted, manifest = resolve_relation_records([record, {**record, "target": "t9"}], targets, registries)
        self.assertEqual(accepted, {"t1": {"relationship": "幼なじみ"}})
        self.assertTrue(any(item.get("field") == "address" and item["status"] == "rejected" for item in manifest))


class LmStudioContextTests(unittest.TestCase):
    def tearDown(self) -> None:
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = None

    def _request(self) -> DraftRequest:
        return DraftRequest(provider="lmstudio", base_url="http://127.0.0.1:1234/v1", model="m", character_ids=["a"],
                            target_minutes=2, theme="雨の日に二人が小さな約束をする十分な長さのテーマです。")

    def test_every_call_of_a_job_sends_the_job_ceiling_whatever_tier_each_call_selected(self) -> None:
        profile = {"provider": "lmstudio", "contextCeiling": 32768, "effectiveContext": 4096}
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = profile
        sent = []
        for tier in (4096, 8192, 16384):
            profile["effectiveContext"] = tier
            sent.append(lmstudio_context_length(self._request(), system="s", user={}, max_tokens=100))
        self.assertEqual(sent, [32768, 32768, 32768])

    def test_a_profile_without_a_ceiling_keeps_its_own_tier(self) -> None:
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = {"provider": "lmstudio", "effectiveContext": 8192}
        self.assertEqual(lmstudio_context_length(self._request(), system="s", user={}, max_tokens=100), 8192)


if __name__ == "__main__":
    unittest.main()
