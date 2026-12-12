"""Prompt-cache stability of the AI direction and AI draft dialogue calls as they are translated for Anthropic.

Anthropic invalidates its prompt cache when output_config.format changes, so two chunks (or dialogue packets) of one
job must send the same schema, the same system block and the same cached user prefix (v4.1 emoji and v5 tags alike).
"""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from llm_stream_fakes import anthropic_sse_events
from server.app import AiDirectionRequest, DraftRequest
from server.modules.ai_direction_prompt import build_direction_prompt
from server.modules.ai_direction_response import _direction_contract, _request_response
from server.modules.anthropic_messages import messages_payload
from server.modules.draft_dialogue import generate_draft_dialogue
from server.modules.draft_forward_job import _packet_context
from server.modules.llm_contracts import extract_contract_records, merge_record_fields
from server.modules.llm_prompt_profile import canonical_prompt_json, stable_prompt_prefix
from server.registry import deps

CAST = {"cast-a": {"tag_expressions": True, "emoji_expressions": True}}
CAST_CONTEXT = [{"cast": "A", "name": "彩", "profile": "一人称: 私\n話し方: 穏やか"}]
class _Response:
    status = 200
    headers = {"content-type": "text/event-stream"}
    body = '{"records":[]}'

    def __iter__(self):
        return iter([("data: " + json.dumps(event) + "\n").encode() for event in anthropic_sse_events(self.body)])

    def read(self, *_: Any) -> bytes:
        return b""

    def close(self) -> None:
        pass


class _Connection:
    sent: list[dict[str, Any]] = []

    def __init__(self, *_: Any, **__: Any) -> None:
        self.sock = None

    def request(self, method: str, path: str, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
        self.sent.append(json.loads(body.decode("utf-8")))

    def getresponse(self) -> _Response:
        return _Response()

    def close(self) -> None:
        pass


def _request(control: str) -> AiDirectionRequest:
    return AiDirectionRequest(
        base_url="https://api.anthropic.com/v1", model="claude-sonnet-5-5", provider="openai", api_key="k",
        line_ids=["a"], expression_control=control, cast_settings=CAST, allowed_emojis=["😊", "😭"],
        emoji_expressions=control == "emoji", tag_expressions=control == "tags",
        sound_tags=control == "tags", scope_tags=control == "tags",
    )


def _rows(*aliases: str) -> list[dict[str, Any]]:
    return [{"alias": alias, "id": alias, "character_id": "cast-a", "name": "彩", "text": f"台詞{alias}です。",
             "rate": "未設定", "gap": "未設定", "stage": "", "emoji_allowed": True,
             "tag_allowed": True, "sound_allowed": True, "scope_allowed": True} for alias in aliases]


def _send_chunk(control: str, aliases: tuple[str, ...], before: list[dict[str, Any]]) -> dict[str, Any]:
    _Connection.sent = []
    with tempfile.TemporaryDirectory() as directory, patch("http.client.HTTPSConnection", _Connection), \
            patch("server.modules.llm_completion_service._schema_enabled", return_value=True):
        _request_response(_request(control), _rows(*aliases), before, [], CAST_CONTEXT, job_id="cache-test",
                          debug_response_path=Path(directory) / "chunk.txt", on_progress=lambda _: None)
    anthropic = [body for body in _Connection.sent if "output_config" in body or "system" in body]
    assert anthropic, "no Messages request was captured"
    return anthropic[-1]


class DirectionChunkCacheTests(unittest.TestCase):
    def test_two_chunks_send_the_same_schema_system_and_cached_user_prefix(self) -> None:
        for control in ("emoji", "tags"):
            with self.subTest(control=control):
                first = _send_chunk(control, ("L1", "L2"), [])
                second = _send_chunk(control, ("L31", "L32"), _rows("L30"))
                self.assertEqual(json.dumps(first["output_config"], sort_keys=True),
                                 json.dumps(second["output_config"], sort_keys=True))
                self.assertEqual(first["system"], second["system"])
                self.assertEqual(first["system"][0]["cache_control"], {"type": "ephemeral"})
                one, two = first["messages"][0]["content"], second["messages"][0]["content"]
                self.assertIsInstance(one, list)
                self.assertEqual(one[0], two[0])
                self.assertEqual(one[0]["cache_control"], {"type": "ephemeral"})
                self.assertNotEqual(one[1], two[1])
                self.assertNotIn("cache_control", one[1])
                self.assertIn("request_settings", one[0]["text"])
                self.assertIn("participating_casts", one[0]["text"])
                self.assertNotIn("L1", one[0]["text"])

    def test_the_line_alias_is_not_a_schema_enum(self) -> None:
        for control in ("emoji", "tags"):
            with self.subTest(control=control):
                contract = _direction_contract(_rows("L1", "L2"), control)
                other = _direction_contract(_rows("L31"), control)
                self.assertEqual(contract.response_schema, other.response_schema)
                self.assertEqual(contract.transport_schema(True), other.transport_schema(True))
                self.assertNotIn("enum", contract.schema["properties"]["line"])

    def test_an_unknown_alias_is_still_rejected_per_record_and_its_siblings_are_kept(self) -> None:
        for control in ("emoji", "tags"):
            with self.subTest(control=control):
                contract = _direction_contract(_rows("L1", "L2"), control)
                records, manifest = merge_record_fields(
                    [{"line": "L1", "direction": "明るく"}, {"line": "L99", "direction": "別の行"},
                     {"line": "L2", "direction": "静かに"}], contract)
                self.assertEqual([record["line"] for record in records], ["L1", "L2"])
                self.assertIn({"status": "rejected", "reason": "unknown_owner", "field": "line"}, manifest)

    def test_the_stable_prefix_is_found_on_the_wire_text_of_real_prompts(self) -> None:
        for control in ("emoji", "tags"):
            with self.subTest(control=control):
                _, user = build_direction_prompt(_request(control), _rows("L1"), [], [], CAST_CONTEXT)
                text = canonical_prompt_json(user)
                prefix = stable_prompt_prefix(text)
                self.assertIsNotNone(prefix)
                self.assertTrue(prefix.endswith('"participating_casts":' + canonical_prompt_json(CAST_CONTEXT) + "},"))
                self.assertTrue(text.startswith(prefix))
                self.assertIn('"lines"', text[len(prefix):])
                self.assertEqual(deps.canonical_prompt_json, canonical_prompt_json)


DRAFT_ALIASES = {"cast-a": "A", "cast-b": "B", "cast-c": "C"}
DRAFT_CAST = [{"cast": alias, "name": name, "profile": f"一人称: {first}"}
              for alias, name, first in (("A", "彩", "私"), ("B", "葵", "僕"), ("C", "凛", "俺"))]
DRAFT_CHAPTERS = [
    {"title": "出会い", "objective": "二人が出会う", "speaking_casts": ["A", "B"], "mentioned_casts": ["C"]},
    {"title": "対立", "objective": "意見が割れる", "speaking_casts": ["B", "C"], "mentioned_casts": []},
    {"title": "和解", "objective": "三人で笑う", "speaking_casts": ["A", "B", "C"], "mentioned_casts": []},
]
DEVELOPMENTS = [["D1.1|挨拶する", "D1.2|名前を知る"], ["D2.1|口論する"], ["D3.1|謝る", "D3.2|笑い合う"]]
SOURCE_CHAPTERS = {item.split("|", 1)[0]: index for index, items in enumerate(DEVELOPMENTS) for item in items}
PACKETS = (("D1.1", "D1.2"), ("D2.1",), ("D3.1", "D3.2"))


def _draft_request(control: str) -> DraftRequest:
    tags = control == "tags"
    settings = {cast_id: {"tag_expressions": tags, "sound_tags": tags, "scope_tags": tags, "emoji_expressions": not tags}
                for cast_id in DRAFT_ALIASES}
    return DraftRequest(
        base_url="https://api.anthropic.com/v1", model="claude-sonnet-5-5", provider="openai", api_key="k",
        character_ids=list(DRAFT_ALIASES), target_minutes=3, theme="雨の日の喫茶店で三人が過ごす。",
        expression_control=control, cast_settings=settings, allowed_emojis=["😊", "😭"],
        emoji_expressions=not tags, tag_expressions=tags, sound_tags=tags, scope_tags=tags,
    )


def _generate_packet(control: str, sources: tuple[str, ...], directory: str) -> None:
    selected = [item for items in DEVELOPMENTS for item in items if item.split("|", 1)[0] in sources]
    chapter_index = SOURCE_CHAPTERS[sources[0]]
    prior = [{"character_id": "A", "text": "前の台詞です。"}] if chapter_index else []
    generate_draft_dialogue(
        _draft_request(control), cast_context=DRAFT_CAST, plan={"story_bible": "雨の喫茶店", "chapters": DRAFT_CHAPTERS},
        chapter=_packet_context(DRAFT_CHAPTERS, selected, SOURCE_CHAPTERS), chapter_index=chapter_index,
        requested_characters=300, remaining_characters=900, accepted_dialogue={"lines": prior}, continuity_state="",
        token_budget=4096, cast_alias_by_id=DRAFT_ALIASES, source_targets={source: 150 for source in sources},
        debug_response_path=Path(directory) / f"dialogue-{chapter_index}.txt")


def _send_packet(control: str, sources: tuple[str, ...]) -> dict[str, Any]:
    _Connection.sent = []
    lines = [{"speaker": "A", "text": "こんにちは。"}]
    body = json.dumps({"developments": [{"id": source, "lines": lines, "complete": True} for source in sources]},
                      ensure_ascii=False)
    with tempfile.TemporaryDirectory() as directory, patch("http.client.HTTPSConnection", _Connection), \
            patch.object(_Response, "body", body), \
            patch("server.modules.llm_completion_service._schema_enabled", return_value=True), \
            patch("server.modules.draft_dialogue._schema_stream_enabled", return_value=True):
        _generate_packet(control, sources, directory)
    messages = [item for item in _Connection.sent if "output_config" in item]
    assert messages, "no structured Messages request was captured"
    return messages[0]


def _packet_contract(control: str, sources: tuple[str, ...]) -> Any:
    captured: dict[str, Any] = {}

    def capture(_request: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        raise _Captured

    with tempfile.TemporaryDirectory() as directory, \
            patch("server.modules.draft_dialogue._schema_stream_enabled", return_value=True), \
            patch("server.modules.llm_completion_service.complete_records", side_effect=capture):
        try:
            _generate_packet(control, sources, directory)
        except _Captured:
            pass
    return captured["contract"]


class _Captured(BaseException):
    pass


class RecordedDirectionJobCacheTests(unittest.TestCase):
    """ai_job_7f869c095e17 (Claude Sonnet 5.5, 2026-12-10 01:33 JST): eight chunks (L1-L215, 30 lines each, 5 in the
    last) with the same system and cast prefix reported 0 cached tokens on every chunk. That build sent each chunk's
    line aliases as a schema enum, so output_config.format changed on every chunk (fixed in fa27b852)."""

    CHUNKS = [tuple(f"L{number}" for number in range(start, min(start + 30, 216))) for start in range(1, 216, 30)]

    def test_the_recorded_chunks_send_one_schema_system_and_cached_prefix(self) -> None:
        bodies = [_send_chunk("tags", aliases, _rows(f"L{int(aliases[0][1:]) - 1}") if aliases[0] != "L1" else [])
                  for aliases in self.CHUNKS]
        self.assertEqual([len(aliases) for aliases in self.CHUNKS], [30] * 7 + [5])
        self.assertEqual(len({json.dumps(body["output_config"], sort_keys=True) for body in bodies}), 1)
        self.assertEqual(len({json.dumps(body["system"], sort_keys=True) for body in bodies}), 1)
        prefixes = {json.dumps(body["messages"][0]["content"][0], sort_keys=True) for body in bodies}
        self.assertEqual(len(prefixes), 1)
        self.assertIn("cache_control", next(iter(prefixes)))

    def test_a_per_chunk_alias_enum_changes_the_format_on_every_chunk(self) -> None:
        formats = set()
        for aliases in self.CHUNKS:
            schema = json.loads(json.dumps(_direction_contract(_rows(*aliases), "tags").response_schema))
            schema["properties"]["records"]["items"]["properties"]["line"]["enum"] = list(aliases)
            body = messages_payload({"model": "claude-sonnet-5-5", "messages": [{"role": "user", "content": "x"}],
                                     "response_format": {"type": "json_schema", "json_schema": {"schema": schema}}})
            formats.add(json.dumps(body["output_config"], sort_keys=True))
        self.assertEqual(len(formats), len(self.CHUNKS))


class DraftDialoguePacketCacheTests(unittest.TestCase):
    def test_packets_with_other_speakers_and_developments_send_the_same_cached_prefix(self) -> None:
        for control in ("emoji", "tags"):
            with self.subTest(control=control):
                sent = [_send_packet(control, sources) for sources in PACKETS]
                schemas = {json.dumps(body["output_config"], sort_keys=True) for body in sent}
                self.assertEqual(len(schemas), 1)
                self.assertNotIn("D1.1", schemas.pop())
                self.assertEqual(len({json.dumps(body["system"]) for body in sent}), 1)
                self.assertEqual(sent[0]["system"][0]["cache_control"], {"type": "ephemeral"})
                stable = [body["messages"][0]["content"][0] for body in sent]
                self.assertEqual(stable[0], stable[1])
                self.assertEqual(stable[0], stable[2])
                self.assertEqual(stable[0]["cache_control"], {"type": "ephemeral"})
                for key in ("request_settings", "participating_casts", "story_bible_and_global_outline"):
                    self.assertIn(key, stable[0]["text"])
                self.assertNotIn("current_packet", stable[0]["text"])
                self.assertNotIn("chapter_role", stable[0]["text"])
                rest = [body["messages"][0]["content"][1]["text"] for body in sent]
                self.assertEqual(len(set(rest)), 3)
                self.assertTrue(all("current_packet" in text for text in rest))

    def test_the_ollama_and_strict_schemas_are_the_same_for_every_packet(self) -> None:
        for control in ("emoji", "tags"):
            with self.subTest(control=control):
                contracts = [_packet_contract(control, sources) for sources in PACKETS]
                for strict in (False, True):
                    self.assertEqual(len({json.dumps(item.transport_schema(strict), sort_keys=True)
                                          for item in contracts}), 1)
                line = contracts[0].transport_schema(False)["properties"]["developments"]["items"]
                self.assertEqual(line["properties"]["lines"]["items"]["properties"]["speaker"]["enum"], ["A", "B", "C"])
                self.assertEqual(contracts[1].aliases, frozenset({"D2.1"}))

    def test_a_wrong_development_or_speaker_drops_only_its_own_record(self) -> None:
        for control in ("emoji", "tags"):
            with self.subTest(control=control):
                contract = _packet_contract(control, ("D2.1",))
                content = json.dumps({"developments": [
                    {"id": "D1.1", "lines": [{"speaker": "A", "text": "別の展開です。"}], "complete": True},
                    {"id": "D2.1", "lines": [{"speaker": "Z", "text": "知らない人です。"},
                                             {"speaker": "B", "text": "残る台詞です。😊"}], "complete": True},
                ]}, ensure_ascii=False)
                raw, partial = extract_contract_records(content, contract)
                records, manifest = merge_record_fields(raw, contract)
                self.assertFalse(partial)
                self.assertEqual([(row["source"], row["speaker"], row["text"]) for row in records],
                                 [("D2.1", "B", "残る台詞です。")])
                self.assertIn({"status": "rejected", "reason": "invalid_field", "owner": "D2.1", "field": "speaker"},
                              manifest)
                self.assertIn({"status": "normalized", "reason": "prohibited_emoji", "owner": "D2.1", "field": "text"},
                              manifest)
