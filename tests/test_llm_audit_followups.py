from __future__ import annotations

import scena_test_isolation  # noqa: F401
import server.app  # noqa: F401  (registers the backend dependencies these modules read)
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_script_assistant_v5 import V5Case, line, request, rows_of, run
from server.modules.draft_dialogue import _dialogue_contract
from server.modules.draft_dialogue_prompt import DialogueExpression
from server.app import PROFILE_SUGGESTION_JOBS, PROFILE_SUGGESTION_JOBS_LOCK
from server.modules.profile_suggestion_routes import _run as run_profile_suggestion_job
from server.modules.runtime_state import SCRIPT_ASSISTANT_JOBS
from server.modules.script_assistant_jobs import run_script_assistant_job
from server.modules import llm_completion_service as service
from server.registry import deps
from server.modules.dialogue_text_hygiene import lift_leading_stage_direction, strip_reasoning_wrappers
from server.draft_protocol import parse_dialogue_protocol
from server.modules.ai_direction_rows import parse_direction_rows
from server.modules.draft_validation import strip_draft_emojis


class DirectionRowHeadTests(unittest.TestCase):
    def test_tolerant_row_heads_are_read(self) -> None:
        for head in ("L1|", "L1 |", "L1 | ", "**L1**|", "**L1** |", "L1｜", "L1 ｜ ", "- L1|", "`L1` |", "l1|", "  L1  |  "):
            with self.subTest(head=head):
                rows = parse_direction_rows(head + "rate=1.10|gap=0.50|direction=静かに", partial=False)
                self.assertEqual(rows.values, {"L1": {"rate": "1.10", "gap": "0.50", "direction": "静かに"}})

    def test_a_dropped_row_does_not_cost_its_siblings(self) -> None:
        rows = parse_direction_rows("L1 | rate=1.1\nnot a row\n**L2**｜gap=0.4\nL3|", partial=False)
        self.assertEqual(rows.values, {"L1": {"rate": "1.1"}, "L2": {"gap": "0.4"}})

    def test_a_cut_off_tolerant_row_keeps_its_complete_items(self) -> None:
        rows = parse_direction_rows("L1 | rate=1.1 | direction=静", partial=True)
        self.assertEqual(rows.values, {"L1": {"rate": "1.1"}})


class StripDraftEmojiTests(unittest.TestCase):
    def test_keycap_is_removed_whole(self) -> None:
        self.assertEqual(strip_draft_emojis("1️⃣ はじめ。2⃣ つぎ。#️⃣"), " はじめ。 つぎ。")

    def test_ordinary_symbols_and_digits_stay(self) -> None:
        text = "1番目○★☆♪ 12 #3 *注"
        self.assertEqual(strip_draft_emojis(text), text)

    def test_catalog_and_pictograph_emoji_are_still_removed(self) -> None:
        self.assertEqual(strip_draft_emojis("こんにちは😊です👨‍👩‍👧。"), "こんにちはです。")


class OwnSpeakerLabelThroughCallersTests(V5Case):
    def test_script_assistant_removes_the_own_name_label_only(self) -> None:
        for generated, expected in (
            ("A|彩「おはようございます。」||tags=NONE", "おはようございます。"),
            ("A|彩：おはようございます。||tags=NONE", "おはようございます。"),
            ("A|蓮：おはようございます。||tags=NONE", "蓮：おはようございます。"),
        ):
            with self.subTest(generated=generated):
                job, _ = run(request("insert"), generated)
                self.assertEqual(rows_of(job)[0]["text"], expected)

    def test_cast_compose_removes_the_own_name_label_only(self) -> None:
        for generated, expected in (("R1|A|彩：言い直し。", "言い直し。"), ("R1|A|蓮：言い直し。", "蓮：言い直し。")):
            with self.subTest(generated=generated):
                job, _ = run(request("cast-compose", character_ids=["a"]), generated, line("target", "a", "言い直す前。"))
                self.assertEqual(rows_of(job)[0]["text"], expected)

    def test_draft_dialogue_removes_the_own_name_label_even_when_the_name_is_shared(self) -> None:
        cast = [{"name": "彩", "cast": "A"}, {"name": "彩", "cast": "B"}]
        expression = DialogueExpression(
            tags_job=False, wording={"field": "emoji"}, field="emoji", enabled_by_alias={}, allowed_emojis=set(),
            tag_kinds=frozenset(), base_field=False)
        contract = _dialogue_contract(
            SimpleNamespace(expression_control="emoji", simultaneous_cues=False), expression,
            cast_alias_by_id={"c1": "A", "c2": "B"}, cast_context=cast, development_ids=["D1"])
        records = contract.legacy_parser("A|彩「おはよう。」\nB|彩：こんにちは。\nA|蓮：ありがとう。")
        self.assertEqual([record["text"] for record in records], ["おはよう。", "こんにちは。", "蓮：ありがとう。"])


PROVIDER_BODY = 'HTTP 500 {"error": {"message": "internal failure", "api_key": "sk-secret-123456"}}'


class UserFacingFailureTests(V5Case):
    def test_script_assistant_final_failure_never_shows_the_provider_text(self) -> None:
        from test_script_assistant_v5 import project
        req = request("insert")
        SCRIPT_ASSISTANT_JOBS["job-x"] = {"id": "job-x", "status": "planning", "cancelRequested": False, "expressionControl": "tags"}
        with (
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/script-assistant-audit-test")),
            patch("server.modules.script_assistant_jobs._call", side_effect=RuntimeError(PROVIDER_BODY)),
            patch("server.modules.script_assistant_fitting.context_limit", return_value=32768),
        ):
            run_script_assistant_job("job-x", req, project(line("target", "a")))
        job = SCRIPT_ASSISTANT_JOBS["job-x"]
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["message"], "提案を生成できませんでした: LLM呼び出しに失敗しました。")
        self.assertNotIn("sk-secret", str(job))

    def test_a_japanese_message_for_the_owner_still_passes_through(self) -> None:
        from test_script_assistant_v5 import project
        SCRIPT_ASSISTANT_JOBS["job-y"] = {"id": "job-y", "status": "planning", "cancelRequested": False, "expressionControl": "tags"}
        with (
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/script-assistant-audit-test")),
            patch("server.modules.script_assistant_jobs._call", side_effect=RuntimeError("接続先の設定を確認してください。")),
            patch("server.modules.script_assistant_fitting.context_limit", return_value=32768),
        ):
            run_script_assistant_job("job-y", request("insert"), project(line("target", "a")))
        self.assertEqual(SCRIPT_ASSISTANT_JOBS["job-y"]["message"], "提案を生成できませんでした: 接続先の設定を確認してください。")

    def test_profile_suggestion_failure_never_shows_the_provider_text(self) -> None:
        with PROFILE_SUGGESTION_JOBS_LOCK:
            PROFILE_SUGGESTION_JOBS["p-x"] = {"id": "p-x", "status": "generating"}
        try:
            with patch("server.modules.profile_suggestions.suggest_character_profile_completion",
                       side_effect=RuntimeError(PROVIDER_BODY)):
                run_profile_suggestion_job("p-x", SimpleNamespace())
            job = PROFILE_SUGGESTION_JOBS["p-x"]
            self.assertEqual(job["status"], "failed")
            self.assertEqual(job["error"], "LLM呼び出しに失敗しました。")
            self.assertNotIn("sk-secret", str(job))
        finally:
            with PROFILE_SUGGESTION_JOBS_LOCK:
                PROFILE_SUGGESTION_JOBS.pop("p-x", None)


CARD = {"temperature": 0.3, "topK": 20, "minP": 0.05, "thinking": False}
LOGICAL = SimpleNamespace(provider="scena-local", base_url="", model="m", api_key="")
RESOLVED = SimpleNamespace(provider="openai", base_url="http://127.0.0.1:18080/v1", model="m", api_key="x")
THOUGHT = '<think>{"records":[{"field":"instruction","value":"FROM-THOUGHT"}]}</think>'
ANSWER = '\u200b{"records":[{"field":"instruction","value":"こん\u200bにちは"}]}\u2060'
CLEAN = '{"records":[{"field":"instruction","value":"こんにちは"}]}'


class StructuredResponseHygieneTests(unittest.TestCase):
    def records(self, *, stream: bool):
        overrides = dict(
            resolve_logical_llm_request=lambda r: LOGICAL, resolve_local_llm_request=lambda r: RESOLVED,
            resolve_llm_settings=lambda *a: CARD,
            resolve_default_llm=lambda: {"provider": "scena-local", "baseUrl": "", "settings": CARD},
            openai_nonstream_payload=lambda *a: {"choices": [{"message": {"content": THOUGHT + ANSWER}, "finish_reason": "stop"}]},
            openai_stream_text_completion=lambda *a, **k: THOUGHT + ANSWER,
            prepare_draft_llm_call=lambda *a, **k: k.get("max_tokens", 100),
            validate_external_call_context=lambda **k: None,
            begin_llm_observation=lambda *a, **k: {"startedAt": 0, "model": "m"},
            finish_llm_observation=lambda *a, **k: None, apply_ollama_context=lambda *a, **k: None,
        )
        originals = {name: getattr(deps, name) for name in overrides}
        for name, value in overrides.items():
            setattr(deps, name, value)
        try:
            with patch.object(service, "_schema_enabled", return_value=True):
                return deps.complete_records(LOGICAL, contract=deps.instruction_contract(), system="S", user={"a": 1},
                                             max_tokens=100, temperature=0.7, stream=stream)
        finally:
            for name, value in originals.items():
                setattr(deps, name, value)

    def test_non_streaming_structured_response_loses_thought_and_invisible_characters(self) -> None:
        result = self.records(stream=False)
        self.assertEqual(result.transport.content, CLEAN)
        self.assertIn("こんにちは", str(result.records))
        self.assertNotIn("FROM-THOUGHT", str(result.records))

    def test_streaming_structured_response_gets_the_same_hygiene(self) -> None:
        self.assertEqual(self.records(stream=True).transport.content, CLEAN)


class ThinkAndStageDirectionTests(unittest.TestCase):
    def test_an_unclosed_think_tag_in_the_middle_keeps_the_text_and_the_sibling_lines(self) -> None:
        self.assertEqual(strip_reasoning_wrappers("答え<think>x"), "答えx")
        raw = "NORMAL|A|はい。<think>メモ||emoji=NONE\nNORMAL|B|次の行||emoji=NONE"
        lines = parse_dialogue_protocol(strip_reasoning_wrappers(raw), allowed_speakers={"A", "B"})["lines"]
        self.assertEqual([line["text"] for line in lines], ["はい。メモ", "次の行"])

    def test_an_unclosed_think_block_that_starts_the_response_is_dropped_to_the_end(self) -> None:
        self.assertEqual(strip_reasoning_wrappers("  <think>途中で切れ\nA|仮"), "")
        self.assertEqual(strip_reasoning_wrappers("<think>x</think>答え<think>y"), "答えy")

    def test_parenthesised_text_that_is_not_a_direction_stays_in_the_line(self) -> None:
        for text in ("（株）山田商事です", "(1)まず説明します", "（有）田中です", "（１２）次です", "①まず", "(ii)次に", "（a）これ"):
            with self.subTest(text=text):
                self.assertEqual(lift_leading_stage_direction(text, {}), (text, {}))

    def test_a_real_stage_direction_still_moves(self) -> None:
        self.assertEqual(lift_leading_stage_direction("（笑いながら）こんにちは", {}),
                         ("こんにちは", {"direction": "笑いながら"}))
        self.assertEqual(lift_leading_stage_direction("(小声で)こんにちは", {"direction": "NONE"}),
                         ("こんにちは", {"direction": "小声で"}))
        self.assertEqual(lift_leading_stage_direction("（笑いながら）こんにちは", {"direction": "静かに"})[1], {"direction": "静かに"})


class ScriptAssistantRedundantTagTests(V5Case):
    def test_a_line_start_tag_equal_to_the_proposed_base_is_not_repeated_in_the_text(self) -> None:
        job, _ = run(request("insert"), "A|おはよう、いい天気。||tags=wistful@line_start;shy@いい天気|base=wistful|rate=1.1")
        row = rows_of(job)[0]
        self.assertEqual(row["baseDelivery"], ["wistful"])
        self.assertEqual(row["text"], "おはよう、[shy]いい天気。")


class ScriptAssistantTagsInvisibleTests(unittest.TestCase):
    """The two U+200B seen in a tags proposal were the preview's scope-marker spans (display only); the response itself is clean."""

    RAW = (
        "A|ええ…夜風の音に耳を澄ませていると、ほんの少しだけ。||tags=wistful@line_start;<slow>@耳を澄ませて"
        "|base=wistful|rate=0.92|gap=0.60|direction=静かに翳りをにじませる|cue=NONE"
    )

    def test_parsed_line_and_every_field_carry_no_invisible_character(self) -> None:
        from server.modules.script_assistant_tags import parse_assistant_lines

        request = SimpleNamespace(expression_control="tags", operation="direction")
        raw = self.RAW.replace("ええ", "え\u200bえ").replace("静かに", "静\u2060かに").replace("wistful@", "wistful\u200b@")
        lines = parse_assistant_lines(request, raw, allowed_speakers={"A"}, speaker_aliases={})
        self.assertEqual(len(lines), 1)
        blob = repr(lines)
        for invisible in ("\u200b", "\u2060", "\u200e"):
            self.assertNotIn(invisible, blob)


if __name__ == "__main__":
    unittest.main()
