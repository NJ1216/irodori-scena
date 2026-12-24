from __future__ import annotations

import scena_test_isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import AiDirectionRequest, DraftDirectionRequest
from server.modules.ai_direction_prompt import JSON_RECORD_RULE, JSON_STRICT_RECORD_RULE, PIPE_RECORD_RULE, build_direction_prompt, json_protocol_system
from server.modules.ai_direction_response import _direction_contract, _parse, _performance_patch, _record_values, _request_response
from server.modules.ai_direction_salvage import direction_record_extractor
from server.modules.llm_contracts import merge_record_fields
from server.modules.llm_degeneration import (
    REPEAT_COUNT_LIMIT, REPEAT_RUN_LIMIT, REPEAT_UNIT_MAX, REPEAT_UNIT_MIN, SHORT_UNIT_MAX, WHITESPACE_RUN_LIMIT, degeneration_cut, stop_on_degeneration,
    StreamDegenerationStop,
)
from server.registry import deps

FIXTURES = Path(__file__).parent / "fixtures"
CAST = {"cast-a": {"tag_expressions": True}}


def _fixture(number: str) -> str:
    return (FIXTURES / f"v5-direction-degenerate-chunk-{number}.txt").read_text(encoding="utf-8")


def _request(**overrides: Any) -> AiDirectionRequest:
    """The AI draft's direction pass: on Ollama only that still sends the schema (AI direction sends text rows)."""
    fields: dict[str, Any] = {
        "base_url": "http://127.0.0.1:11434/v1", "model": "gemma4:31b-mlx", "provider": "ollama", "line_ids": ["a"],
        "expression_control": "tags", "emoji_expressions": False, "cast_settings": CAST,
        "tag_expressions": True, "sound_tags": True, "scope_tags": True,
    }
    fields.update(overrides)
    return DraftDirectionRequest(**fields)


def _rows(*aliases: str) -> list[dict[str, Any]]:
    return [{"alias": alias, "id": alias, "character_id": "cast-a", "name": "彩", "text": "とんでもないアプリがあるんよ！",
             "rate": "未設定", "gap": "未設定", "stage": "", "tag_allowed": True, "sound_allowed": True, "scope_allowed": True}
            for alias in aliases]


class _Replay:
    """Feed a recorded response through the production streaming path of a tags job, as the Ollama transport would."""

    def __init__(self, text: str, step: int = 37) -> None:
        self.text, self.step, self.sent = text, step, ""

    def __call__(self, request: Any, *, on_progress=None, **_: Any) -> tuple[str, None]:
        for end in range(self.step, len(self.text) + self.step, self.step):
            self.sent = self.text[:end]
            if on_progress:
                on_progress(self.sent)
        return self.text, None


def _run(text: str, alias: str, **request_overrides: Any) -> tuple[str, Any]:
    replay = _Replay(text)
    with tempfile.TemporaryDirectory() as directory, patch("server.modules.ollama_native.ollama_native_completion", replay):
        projected = _request_response(
            _request(**request_overrides), _rows(alias), [], [], None, job_id="schema-mode-test",
            debug_response_path=Path(directory) / "chunk.txt", on_progress=lambda _: None,
        )
    return projected[0], replay


def _complete(text: str, alias: str) -> Any:
    replay = _Replay(text)
    rows = _rows(alias)
    with tempfile.TemporaryDirectory() as directory, patch("server.modules.ollama_native.ollama_native_completion", replay):
        return deps.complete_records(
            _request(), contract=_direction_contract(rows, "tags"), system="s", user={}, max_tokens=512, stream=True,
            debug_response_path=Path(directory) / "chunk.txt", job_id="schema-mode-test",
        )


class SchemaAndProtocolTests(unittest.TestCase):
    def test_tags_schema_requires_only_the_line_and_keeps_the_fields_optional(self) -> None:
        schema = _direction_contract(_rows("L1"), "tags").schema
        self.assertEqual(schema["required"], ["line"])
        self.assertEqual(set(schema["properties"]), {"line", "tags", "base", "rate", "gap", "direction"})  # no cue key by default
        cued = _direction_contract(_rows("L1"), "tags", simultaneous_cues=True)
        self.assertEqual(set(cued.schema["properties"]), {"line", "tags", "base", "rate", "gap", "direction", "cue"})
        self.assertEqual(cued.schema["required"], ["line"])
        strict = cued.transport_schema(True)["properties"]["records"]["items"]
        # The sent schemas offer no base key (2026-12-11); the validation schema above keeps it for old outputs.
        self.assertEqual(strict["required"], ["line", "tags", "rate", "gap", "direction", "cue"])
        self.assertNotIn("base", cued.transport_schema(False)["properties"]["records"]["items"]["properties"])

    def test_the_emoji_schema_keeps_its_cue_key_whatever_the_cue_setting(self) -> None:
        self.assertIn("cue", _direction_contract(_rows("L1")).schema["properties"])

    def test_the_json_protocol_names_the_tags_field_for_the_tag_records(self) -> None:
        for rule in (JSON_RECORD_RULE, JSON_STRICT_RECORD_RULE):
            self.assertIn('`TAG@TARGET` の記録は"tags"項目に入れ', rule)

    def test_emoji_schema_is_unchanged(self) -> None:
        contract = _direction_contract(_rows("L1"))
        self.assertEqual(contract.schema["required"], ["line", "emoji", "rate", "gap", "direction", "cue"])
        self.assertIsNone(contract.schema_system)
        self.assertIsNone(contract.stream_stop)
        self.assertIsNone(contract.record_extractor)

    def test_schema_mode_describes_json_and_legacy_keeps_the_pipe_text(self) -> None:
        system, _ = build_direction_prompt(_request(), _rows("L1"), [], [], None)
        self.assertIn(PIPE_RECORD_RULE, system)
        schema_system = json_protocol_system(system)
        self.assertIn(JSON_RECORD_RULE, schema_system)
        self.assertNotIn(PIPE_RECORD_RULE, schema_system)
        self.assertNotIn("L番号|項目名=値|...", schema_system)
        self.assertEqual(schema_system.replace(JSON_RECORD_RULE, PIPE_RECORD_RULE), system)

    def test_the_call_uses_the_json_text_in_schema_mode_and_the_pipe_text_on_fallback(self) -> None:
        seen: list[str] = []

        def native(request: Any, *, system: str, **_: Any) -> tuple[str, None]:
            seen.append(system)
            return '{"records": []}', None

        contract = _direction_contract(_rows("L1"), "tags")
        with tempfile.TemporaryDirectory() as directory, patch("server.modules.ollama_native.ollama_native_completion", native):
            deps.complete_records(_request(), contract=contract, system="x " + PIPE_RECORD_RULE, user={}, max_tokens=64,
                                  stream=True, debug_response_path=Path(directory) / "c.txt")
        self.assertIn(JSON_RECORD_RULE, seen[0])
        with patch.dict("os.environ", {"SCENA_DISABLE_STRUCTURED_OUTPUT": "1"}), \
                patch("server.modules.llm_client.openai_stream_text_completion", side_effect=lambda *a, system, **k: seen.append(system) or "") :
            deps.complete_records(_request(), contract=contract, system="x " + PIPE_RECORD_RULE, user={}, max_tokens=64, stream=True)
        self.assertIn(PIPE_RECORD_RULE, seen[1])
        self.assertIn(contract.legacy_suffix, seen[1])


class StrictTransportTests(unittest.TestCase):
    def test_strict_structured_outputs_get_every_key_required_and_a_null_instruction(self) -> None:
        contract = _direction_contract(_rows("L1"), "tags")
        strict = contract.transport_schema(True)["properties"]["records"]["items"]
        self.assertEqual(strict["required"], ["line", "tags", "rate", "gap", "direction"])
        self.assertEqual(set(strict["required"]), set(strict["properties"]))
        relaxed = contract.transport_schema(False)["properties"]["records"]["items"]
        self.assertEqual(relaxed["required"], ["line"])
        system, _ = build_direction_prompt(_request(), _rows("L1"), [], [], None)
        self.assertIn("nullにする", json_protocol_system(system, True))
        self.assertIn(JSON_STRICT_RECORD_RULE, json_protocol_system(system, True))
        self.assertIn("提案のない項目はプレースホルダーを書かず省略する", json_protocol_system(system, False))

    def _payload(self, provider: str) -> tuple[Any, str]:
        seen: dict[str, Any] = {}
        contract = _direction_contract(_rows("L1"), "tags")
        system = "x " + PIPE_RECORD_RULE

        def native(request: Any, *, system: str, format_schema: Any, **_: Any) -> tuple[str, None]:
            seen.update(schema=format_schema, system=system)
            return '{"records": []}', None

        def streaming(request: Any, *, system: str, response_format: Any, **_: Any) -> str:
            seen.update(schema=response_format["json_schema"]["schema"], strict=response_format["json_schema"]["strict"], system=system)
            return '{"records": []}'

        with patch("server.modules.ollama_native.ollama_native_completion", native), \
                patch("server.modules.llm_client.openai_stream_text_completion", streaming), \
                patch("server.modules.llm_completion_service._schema_enabled", return_value=True):
            deps.complete_records(_request(provider=provider), contract=contract, system=system, user={}, max_tokens=64, stream=True)
        return seen["schema"]["properties"]["records"]["items"], seen["system"]

    def test_the_request_payload_matches_the_transport_and_the_prompt_matches_the_payload(self) -> None:
        item, system = self._payload("ollama")
        self.assertEqual(item["required"], ["line"])
        self.assertIn(JSON_RECORD_RULE, system)
        item, system = self._payload("openai")
        self.assertEqual(set(item["required"]), set(item["properties"]))
        self.assertIn(JSON_STRICT_RECORD_RULE, system)

    def test_the_emoji_contract_has_no_strict_variant(self) -> None:
        contract = _direction_contract(_rows("L1"))
        self.assertEqual(contract.transport_schema(True), contract.response_schema)
        self.assertEqual(contract.response_schema["properties"]["records"]["items"]["required"],
                         ["line", "emoji", "rate", "gap", "direction", "cue"])


class RecordedDegenerateResponseTests(unittest.TestCase):
    def test_chunk_01_keeps_the_valid_fields_written_before_the_whitespace(self) -> None:
        projected, _ = _run(_fixture("01"), "L1")
        self.assertEqual(projected, "L1|tags=excited@line_start;delighted@とんでもないアプリがあるんよ！|base=cheerful, animated")

    def test_chunk_08_keeps_every_field_of_the_unclosed_record(self) -> None:
        projected, _ = _run(_fixture("08"), "L211")
        self.assertEqual(
            projected,
            "L211|tags=excited@line_start;brief pause@よし、いくで！;enthusiastic@せーの！|base=cheerful, animated|rate=1.2|gap=0.2|direction=勢いよく",
        )

    def test_chunk_07_rejects_pipe_polluted_values_and_what_was_written_after_them(self) -> None:
        projected, _ = _run(_fixture("07"), "L181")
        self.assertEqual(projected, "L181|tags=curious@line_start|base=curious")
        self.assertNotIn("L182", projected)

    def test_chunk_03_keeps_the_valid_fields_and_drops_the_looped_direction(self) -> None:
        projected, replay = _run(_fixture("03"), "L61")
        self.assertEqual(projected, "L61|tags=NONE|base=calm|rate=1.0|gap=0.8")
        self.assertLess(len(replay.sent), len(_fixture("03")))  # the stream was cut before the end of the loop

    def test_a_degeneration_stop_is_reported_as_a_partial_response(self) -> None:
        result = _complete(_fixture("03"), "L61")
        self.assertIn("degeneration_stop", result.transport.warnings)
        self.assertTrue(result.transport.partial)
        self.assertNotIn("もたつくように的にもたつくように的に", result.raw_response)
        self.assertEqual([record["line"] for record in result.records], ["L61"])

    def test_the_whitespace_runs_of_chunks_01_and_08_stop_the_stream_and_keep_the_prefix(self) -> None:
        for number, alias in (("01", "L1"), ("08", "L211")):
            result = _complete(_fixture(number), alias)
            self.assertIn("degeneration_stop", result.transport.warnings, number)
            self.assertEqual(result.raw_response, _fixture(number).rstrip(), number)
            self.assertEqual(result.records[0]["base"], "cheerful, animated", number)

    def test_a_healthy_response_is_not_stopped_and_is_not_warned(self) -> None:
        text = '{"records": [{"line": "L1", "tags": "calm@line_start", "rate": "1.0"}]}'
        result = _complete(text, "L1")
        self.assertEqual(result.transport.warnings, ())
        self.assertEqual(result.records, ({"line": "L1", "tags": "calm@line_start", "rate": "1.0"},))


class SalvageTests(unittest.TestCase):
    def _extract(self, content: str, *aliases: str) -> list[dict[str, Any]]:
        return direction_record_extractor(frozenset(aliases))(content)[0]

    def test_a_record_without_a_complete_line_is_not_salvaged(self) -> None:
        self.assertEqual(self._extract('{"records": [{"tags": "calm@line_start", "line": "L1', "L1"), [])
        self.assertEqual(self._extract('{"records": [{"line": "L9", "tags": "calm@line_start"', "L1"), [])

    def test_a_cut_value_is_never_kept_but_the_complete_ones_before_it_are(self) -> None:
        records = self._extract('{"records": [{"line": "L1", "base": "calm", "direction": "静かに話', "L1")
        self.assertEqual(records, [{"line": "L1", "base": "calm"}])

    def test_complete_records_before_the_cut_one_are_kept_in_order(self) -> None:
        records = self._extract('{"records": [{"line": "L1", "rate": "1.0"}, {"line": "L2", "gap": "0.5", "tags": "ca', "L1", "L2")
        self.assertEqual(records, [{"line": "L1", "rate": "1.0"}, {"line": "L2", "gap": "0.5"}])

    def test_a_key_name_standing_where_the_last_value_should_be_is_not_a_value(self) -> None:
        records = self._extract('{"records": [{"line": "L1", "rate":    \n\n  "gap"', "L1")
        self.assertEqual(records, [{"line": "L1"}])

    def test_a_field_name_value_is_dropped_only_at_the_very_end_of_the_input(self) -> None:
        self.assertEqual(self._extract('{"records": [{"line": "L1", "tags": "base",', "L1"), [{"line": "L1", "tags": "base"}])
        self.assertEqual(self._extract('{"records": [{"line": "L1", "tags": "base", "rate"', "L1"), [{"line": "L1", "tags": "base"}])

    def test_prose_with_braces_before_the_body_does_not_hide_the_cut_record(self) -> None:
        content = 'Note {x}\n{"records": [{"line": "L1", "tags": "B@2", "gap": "0.'
        self.assertEqual(self._extract(content, "L1"), [{"line": "L1", "tags": "B@2"}])

    def test_a_pipe_record_inside_a_value_is_rejected_with_the_fields_after_it(self) -> None:
        content = '{"records": [{"line": "L1", "tags": "calm@line_start", "rate": "L1|rate=1.0", "gap": "0.5"}]}'
        self.assertEqual(self._extract(content, "L1"), [{"line": "L1", "tags": "calm@line_start"}])

    def test_a_string_followed_by_a_colon_is_a_key_not_a_value(self) -> None:
        records = self._extract('{"records": [{"line": "L1", "rate": "tags": "calm@line_start"', "L1")
        self.assertEqual(records, [{"line": "L1"}])

    def test_the_salvaged_record_still_goes_through_the_field_validation(self) -> None:
        contract = _direction_contract(_rows("L1"), "tags")
        raw = self._extract('{"records": [{"line": "L1", "extra": "x", "base": "calm", "rate": "1.0"', "L1")
        records, manifest = merge_record_fields(raw, contract)
        self.assertEqual(records, [{"line": "L1", "base": "calm", "rate": "1.0"}])
        self.assertIn({"status": "rejected", "reason": "unknown_field", "owner": "L1", "field": "extra"}, manifest)


class DegenerationThresholdTests(unittest.TestCase):
    def test_the_thresholds(self) -> None:
        self.assertEqual((WHITESPACE_RUN_LIMIT, REPEAT_UNIT_MIN, REPEAT_UNIT_MAX, REPEAT_COUNT_LIMIT), (200, 4, 20, 8))
        self.assertEqual((SHORT_UNIT_MAX, REPEAT_RUN_LIMIT), (3, 120))

    def test_a_long_scream_or_prolonged_sound_needs_a_long_run(self) -> None:
        for unit in ("あ", "ー", "あー", "きゃあ"):
            self.assertIsNotNone(degeneration_cut("x" + unit * (REPEAT_RUN_LIMIT // len(unit) + 1)), unit)
            self.assertIsNone(degeneration_cut("x" + unit * ((REPEAT_RUN_LIMIT - 1) // len(unit) - 1)), unit)
        line = '{"records": [{"line": "L1", "tags": "scream@きゃああああああああああああああああああああああ…", "base": "calm"'
        self.assertIsNone(degeneration_cut(line))
        self.assertIsNone(degeneration_cut(line + "ー" * 30))

    def test_laughs_in_a_direction_or_a_tag_target_are_not_a_degeneration(self) -> None:
        for laugh, times in (("あはは！", 8), ("ははは、", 9), ("あっはっはっは！", 8)):
            text = '{"records": [{"line": "L1", "direction": "' + laugh * times
            self.assertIsNone(degeneration_cut(text), laugh)
            result = _complete(text + '", "rate": "1.0"}]}', "L1")
            self.assertNotIn("degeneration_stop", result.transport.warnings, laugh)
            self.assertEqual(result.records[0]["rate"], "1.0", laugh)

    def test_whitespace_run_is_cut_at_its_start_from_the_limit_on(self) -> None:
        self.assertIsNone(degeneration_cut("abc" + " " * (WHITESPACE_RUN_LIMIT - 1)))
        self.assertEqual(degeneration_cut("abc" + " \n" * (WHITESPACE_RUN_LIMIT // 2)), 3)

    def test_the_repeated_phrase_is_cut_where_its_run_begins(self) -> None:
        unit = "もたつくように"
        reaches = -(-REPEAT_RUN_LIMIT // len(unit))
        self.assertIsNone(degeneration_cut("前置き" + unit * (reaches - 1)))
        self.assertEqual(degeneration_cut("前置き" + unit * reaches), 3)
        cut = degeneration_cut(_fixture("03"))
        self.assertIsNotNone(cut, "the real chunk 03 loop is still stopped")
        self.assertLess(cut, len(_fixture("03")) - REPEAT_RUN_LIMIT)

    def test_the_shortest_and_longest_units_count_and_one_more_does_not(self) -> None:
        for size, expected in ((REPEAT_UNIT_MIN, True), (REPEAT_UNIT_MAX, True), (REPEAT_UNIT_MAX + 1, False)):
            unit = "あいうえおかきくけこさしすせそたちつてとなに"[:size]
            count = max(REPEAT_COUNT_LIMIT, -(-REPEAT_RUN_LIMIT // size))
            self.assertEqual(degeneration_cut("x" + unit * count) is not None, expected, size)
            self.assertIsNone(degeneration_cut("x" + unit * (REPEAT_COUNT_LIMIT - 1)), size)

    def test_ordinary_json_indentation_and_text_are_healthy(self) -> None:
        self.assertIsNone(degeneration_cut(_fixture("08").rstrip()))
        self.assertIsNone(degeneration_cut('{"records": [{"line": "L1", "direction": "はははは、そうなんだ、ははは"}'))

    def test_stop_carries_the_healthy_prefix(self) -> None:
        with self.assertRaises(StreamDegenerationStop) as raised:
            stop_on_degeneration("ok" + " " * WHITESPACE_RUN_LIMIT)
        self.assertEqual(raised.exception.content, "ok")
        self.assertEqual(raised.exception.reason, "whitespace_run")


# gemma4:12b-mlx (Ollama, v4.1 emoji job, DEV 2026-12-11): the whole pipe record went into "line", the fields followed.
RECORDED_PIPE_OWNER = (
    '{"records":[{"line": \t"L1|emoji=😌@不思議な縁ですね|rate=0.95|direction=穏やかに微笑み返す"\t,"emoji":"😌@不思議な縁ですね"'
    '\t,"rate":"0.95"\t,"gap":"0.00"\t,"direction":"穏やかに微笑み返す"\t,"cue":"L1"\t}]\t}'
)
EMOJI_JOB = {"expression_control": "emoji", "emoji_expressions": True, "tag_expressions": False, "sound_tags": False,
             "scope_tags": False, "allowed_emojis": ["😌"], "cast_settings": {"cast-a": {"emoji_expressions": True}}}


class PipeRecordOwnerTests(unittest.TestCase):
    def test_the_recorded_emoji_record_keeps_its_line_and_its_emoji_reaches_the_text(self) -> None:
        projected, _ = _run(RECORDED_PIPE_OWNER, "L1", **EMOJI_JOB)
        self.assertEqual(projected, "L1|emoji=😌@不思議な縁ですね|rate=0.95|gap=0.00|direction=穏やかに微笑み返す|cue=L1")
        row = {**_rows("L1")[0], "text": "[gentle]はい。……不思議な縁ですね。"}
        values = _record_values(_parse(projected)["L1"])
        patch_ = _performance_patch(_request(**EMOJI_JOB), row, values, {"😌"})
        self.assertEqual(patch_["text"], "[gentle]はい。……😌不思議な縁ですね。")

    def test_the_pipe_fills_only_the_fields_the_json_record_left_out(self) -> None:
        contract = _direction_contract(_rows("L1", "L2"), "emoji")
        records, manifest = merge_record_fields(
            [{"line": "L1|emoji=😌@はい|rate=1.10", "rate": "0.95"}, {"line": "L2", "direction": "静かに"}], contract)
        self.assertEqual(records, [{"line": "L1", "emoji": "😌@はい", "rate": "0.95"}, {"line": "L2", "direction": "静かに"}])
        self.assertIn({"status": "normalized", "reason": "pipe_record_owner", "field": "line"}, manifest)

    def test_a_pipe_owner_outside_the_request_or_without_an_alias_head_is_still_rejected(self) -> None:
        contract = _direction_contract(_rows("L1"), "emoji")
        for line in ("L9|emoji=😌@はい", "emoji=😌@はい|L1", "|L1"):
            with self.subTest(line=line):
                self.assertEqual(merge_record_fields([{"line": line, "rate": "1.0"}], contract)[0], [])

    def test_a_tags_record_with_a_pipe_line_keeps_its_line_and_its_separate_fields(self) -> None:
        content = '{"records":[{"line":"L1|tags=gentle@line_start","tags":"gentle@line_start","rate":"0.9"}]}'
        projected, _ = _run(content, "L1")
        self.assertEqual(projected, "L1|tags=gentle@line_start|rate=0.9")

    def test_a_tags_record_packed_into_its_line_keeps_the_packed_fields(self) -> None:
        projected, _ = _run('{"records":[{"line":"L1|tags=gentle@line_start|rate=0.9"}]}', "L1")
        self.assertEqual(projected, "L1|tags=gentle@line_start|rate=0.9")

    def test_a_polluted_value_after_a_pipe_line_is_still_dropped(self) -> None:
        content = '{"records":[{"line":"L1|rate=0.9","direction":"静かに|L2|rate=1.2","gap":"0.5"}]}'
        self.assertEqual(direction_record_extractor(frozenset({"L1", "L2"}))(content)[0], [{"line": "L1|rate=0.9"}])


if __name__ == "__main__":
    unittest.main()
