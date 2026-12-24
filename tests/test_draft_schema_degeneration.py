from __future__ import annotations

import scena_test_isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import AiDirectionRequest, DraftRequest, LlmContractResult, LlmTransportResult, generate_draft_dialogue
from server.modules.llm_degeneration import StreamDegenerationStop
from server.modules.draft_dialogue_prompt import _CUE_JSON_RULE, _schema_line_rule
from server.modules.draft_plan_contracts import draft_plan_contract, plan_from_records
from server.registry import deps

FIXTURE = Path(__file__).parent / "fixtures" / "v5-draft-plan-degenerate.txt"


def _chapter_required(contract: Any, strict: bool) -> list[str]:
    variants = contract.transport_schema(strict)["properties"]["records"]["items"]["anyOf"]
    return next(item["required"] for item in variants if item["properties"]["kind"]["enum"] == ["chapter"])


class PlanContractTests(unittest.TestCase):
    def test_tags_plan_leaves_the_later_chapter_fields_optional_for_ollama_only(self) -> None:
        contract = draft_plan_contract({"A", "B"}, tags=True)
        # Ollama's format is the ordered plan object (test_draft_plan_ordering.py): a chapter needs its objective and
        # scenes, and the later states stay optional.
        chapter = contract.transport_schema(False)["properties"]["chapters"]["items"]
        self.assertEqual(chapter["required"], ["index", "title", "objective", "scenes"])
        self.assertEqual(list(chapter["properties"])[-3:], ["opening", "closing", "novelty"])
        self.assertEqual(
            _chapter_required(contract, True),
            ["kind", "index", "title", "objective", "scenes", "opening", "closing", "novelty"],
        )
        self.assertIsNotNone(contract.stream_stop)

    def test_the_v41_plan_contract_is_unchanged(self) -> None:
        contract = draft_plan_contract({"A", "B"})
        self.assertEqual(contract.transport_schema(True), contract.transport_schema(False))
        self.assertEqual(len(_chapter_required(contract, False)), 8)
        self.assertIsNone(contract.stream_stop)
        self.assertIsNone(contract.strict_response_schema_override)

    def test_the_real_whitespace_run_stops_the_stream_and_the_chapter_written_before_it_is_kept(self) -> None:
        text = FIXTURE.read_text(encoding="utf-8")
        self.assertGreater(len(text) - len(text.rstrip()), 200)
        seen: list[list[str]] = []

        def native(request: Any, *, on_progress=None, format_schema=None, **_: Any) -> tuple[str, None]:
            seen.append(list(format_schema["properties"]))
            for end in range(50, len(text) + 50, 50):
                on_progress(text[:end])
            return text, None

        request = AiDirectionRequest(base_url="http://127.0.0.1:11434/v1", model="m", provider="ollama", line_ids=["a"])
        with tempfile.TemporaryDirectory() as directory, patch("server.modules.ollama_native.ollama_native_completion", native):
            result = deps.complete_records(
                request, contract=draft_plan_contract({"A", "B"}, tags=True), system="s", user={}, max_tokens=2048,
                stream=True, debug_response_path=Path(directory) / "plan.txt",
            )
        self.assertEqual(seen, [["title", "story", "ending", "chapters", "cast"]])
        self.assertIn("degeneration_stop", result.transport.warnings)  # a recorded record-array plan is still read
        self.assertTrue(result.transport.partial)
        self.assertEqual(result.raw_response, text.rstrip())
        plan = plan_from_records(result.records)
        self.assertEqual(plan["title"], "氷の眠りと、再会の記憶")
        self.assertEqual(sorted(plan["cast_contexts"]), ["A", "B"])
        self.assertEqual(plan["chapters"][0]["title"], "氷の眠りと、再会の記憶")
        self.assertEqual(len(plan["chapters"][0]["beats"]), 3)  # the three scenes written before the break


class DialogueContractTests(unittest.TestCase):
    def _generate(self, **request_overrides: Any) -> Any:
        request = DraftRequest(base_url="http://127.0.0.1:9999/v1", model="m", character_ids=["cast-a"], target_minutes=1,
                               theme="二つの展開を続ける。", **request_overrides)
        response = LlmContractResult(records=(), mode="schema", raw_response="", manifest=(),
                                     transport=LlmTransportResult(content="", partial=True))
        capabilities = {"structuredOutput": {"streaming": {"state": "schema_validated"}}}
        with patch("server.modules.llm_completion_service.complete_records", return_value=response) as completion, \
                patch("server.modules.llm_registry_metadata.resolve_llm_capabilities", return_value=capabilities):
            generate_draft_dialogue(
                request, cast_context=[{"cast": "A", "name": "莉里"}], plan={"story_bible": "", "chapters": []},
                chapter={"title": "章", "beats": ["D1.1|導入"]}, chapter_index=0, requested_characters=320,
                remaining_characters=320, accepted_dialogue={"lines": []}, continuity_state="",
                completion_ledger={"completed_sources": [], "completed_chapters": [], "confirmed_closing_states": []},
                token_budget=6144, cast_alias_by_id={"cast-a": "A"})
        return completion.call_args.kwargs

    @staticmethod
    def _line(contract: Any, strict: bool) -> dict[str, Any]:
        return contract.transport_schema(strict)["properties"]["developments"]["items"]["properties"]["lines"]["items"]

    def test_v41_dialogue_keeps_its_schema_and_has_no_degeneration_stop(self) -> None:
        call = self._generate()
        contract = call["contract"]
        self.assertEqual(contract.transport_schema(True), contract.transport_schema(False))
        self.assertEqual(self._line(contract, False)["required"], ["speaker", "text", "emoji", "rate", "gap", "direction", "cue"])
        self.assertIsNone(contract.stream_stop)
        self.assertIn("各発話はspeaker、text、emoji、rate、gap、direction、cueを持つ。speaker", call["system"])

    def test_tags_dialogue_requires_every_key_but_cue_for_ollama_and_every_key_for_strict_transports(self) -> None:
        for cues in (False, True):
            relaxed = self._line(self._generate(expression_control="tags", simultaneous_cues=cues)["contract"], False)
            self.assertEqual(relaxed["required"], ["speaker", "text", "tags", "rate", "gap", "direction"])
        contract = self._generate(expression_control="tags")["contract"]
        strict = self._line(contract, True)
        self.assertEqual(set(strict["required"]), set(strict["properties"]))
        self.assertIsNotNone(contract.stream_stop)

    def test_laughs_in_dialogue_text_are_not_a_degeneration(self) -> None:
        stop = self._generate(expression_control="tags")["contract"].stream_stop
        for laugh, times in (("あはは！", 8), ("ははは、", 9), ("あっはっはっは！", 8)):
            stop('{"D1.1": {"lines": [{"speaker": "A", "text": "' + laugh * times)  # raises when the stream would be cut
        with self.assertRaises(StreamDegenerationStop):
            stop('{"D1.1": {"lines": [{"speaker": "A", "text": "' + "あはは！" * 40)

    def test_the_dialogue_schema_has_a_cue_key_only_when_simultaneous_cues_are_on(self) -> None:
        plain = self._generate(expression_control="tags")
        for strict in (True, False):
            self.assertNotIn("cue", self._line(plain["contract"], strict)["properties"])
        self.assertNotIn("cue", plain["system"].split("例: ")[-1])
        self.assertNotIn("cueを", plain["system"].split("各発話は")[1].split("。")[0])
        cued = self._generate(expression_control="tags", simultaneous_cues=True)
        for strict in (True, False):
            self.assertIn("cue", self._line(cued["contract"], strict)["properties"])
        self.assertIn("cue", self._line(cued["contract"], True)["required"])
        self.assertNotIn("cue", self._line(cued["contract"], False)["required"])
        self.assertIn("cue", self._line(self._generate()["contract"], True)["properties"])

    def test_the_line_rule_states_the_schema_that_is_sent(self) -> None:
        self.assertIn("null", _schema_line_rule(True, True, "tags", True))
        relaxed = _schema_line_rule(True, False, "tags", False)
        self.assertIn("speaker、text、tags、rate、gap、directionを必ず持ち", relaxed)
        self.assertIn("null", relaxed)
        self.assertIn("cueは提案する値がある場合だけ書き", relaxed)
        self.assertNotIn("cue", _schema_line_rule(True, False, "tags", False, False))
        self.assertIn("speaker、text、tags、base、rate", _schema_line_rule(True, True, "tags", True))

    def test_simultaneous_cues_are_described_as_json_in_schema_mode_on_a_tags_job(self) -> None:
        tags = self._generate(expression_control="tags", simultaneous_cues=True)["system"]
        self.assertIn(_CUE_JSON_RULE, tags)
        self.assertNotIn("NORMAL|A|", tags)
        emoji = self._generate(simultaneous_cues=True)["system"]
        self.assertIn("`NORMAL|A|せーの！`", emoji)
        self.assertNotIn(_CUE_JSON_RULE, emoji)


if __name__ == "__main__":
    unittest.main()
