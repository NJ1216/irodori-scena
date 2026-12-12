"""Voice Design suggestions on a v5 (tags) model: per-field acceptance of trial and emotion lines with tags."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from server.app import VoiceDesignSuggestionRequest, app
from server.modules.llm_response_formatters import parse_voice_design
from server.modules.llm_tag_policy import TagReport
from server.modules.suggestions import suggest_voice_design_completion
from server.modules.anthropic_messages import messages_payload
from server.modules.voice_design_tags import TAG_FIELDS, v5_suggestion_texts, voice_design_system_prompt_v5

CAPS = "server.modules.tts_registry.selected_model_capabilities"
COMPLETE = {
    "AGE": "20代", "GENDER": "女性", "PITCH": "低い", "QUALITY": "透明感のある", "STYLE": "穏やか",
    "NOTES": "語尾はやわらかく", "BASELINE_TEXT": "こんにちは。今日は穏やかにお話しします。",
    "NORMAL_TEXT": "今日はいつもどおり、落ち着いて進めましょう。",
    "JOY_TEXT": "わあ、とても嬉しいです！", "JOY_TAGS": "laughing@わあ; cheerful@とても",
    "ANGER_TEXT": "それは、見過ごせません。", "ANGER_TAGS": "angry@見過ごせ",
    "SORROW_TEXT": "少しだけ、寂しくなりました。", "DELIGHT_TEXT": "やった、素敵ですね。",
}


def _request(**overrides: Any) -> VoiceDesignSuggestionRequest:
    return VoiceDesignSuggestionRequest(
        base_url="http://127.0.0.1:9999/v1", model="test-model", keywords="穏やかな大人の女性",
        expression_control="tags", **overrides,
    )


def _suggest(
    fields: dict[str, str], *, raw: str | None = None, partial: bool = False, mode: str | None = None,
    request_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def complete(_request: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        contract = kwargs["contract"]
        if raw is not None:
            records, response_mode = contract.legacy_parser(raw), mode or "legacy"
        else:
            records, response_mode = [{"field": key, "value": value} for key, value in fields.items()], "schema"
        return SimpleNamespace(
            records=records, raw_response=raw or "", mode=response_mode, transport=SimpleNamespace(partial=partial),
        )

    with (
        patch("server.modules.llm_completion_service.complete_records", side_effect=complete),
        patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/scena-voice-design-v5")),
    ):
        result = suggest_voice_design_completion(_request(**(request_fields or {})))
    result["_captured"] = captured
    return result


class PromptTests(unittest.TestCase):
    def test_prompt_properties(self) -> None:
        prompt = voice_design_system_prompt_v5()
        self.assertIsNone(re.search(r"emoji|絵文字|v5|世代", prompt, re.IGNORECASE))
        for scope in ("whisper", "soft", "slow", "fast", "forceful", "emphasis", "stress"):
            self.assertIn(scope, prompt)
        for key in TAG_FIELDS:
            self.assertIn(key, prompt)
        self.assertNotIn("NORMAL_TAGS", prompt)
        self.assertIn("TAG@TARGET", prompt)
        self.assertIn("NONE", prompt)
        self.assertIn("laughing", prompt)

    def test_v5_prompt_offers_the_normal_pitch_and_the_parser_accepts_it_in_both_flows(self) -> None:
        self.assertIn("'普通'", voice_design_system_prompt_v5())
        self.assertEqual(_suggest({**COMPLETE, "PITCH": "普通"})["voiceDesign"]["pitch"], "普通")
        self.assertEqual(_suggest({**COMPLETE, "PITCH": "やや低い"})["voiceDesign"]["pitch"], "やや低い")

    def test_emoji_job_keeps_the_emoji_prompt(self) -> None:
        captured: dict[str, Any] = {}

        def complete(_request: Any, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(records=[{"field": "AGE", "value": "20代"}])

        with (
            patch("server.modules.llm_completion_service.complete_records", side_effect=complete),
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/scena-voice-design-v5")),
        ):
            suggest_voice_design_completion(_request().model_copy(update={"expression_control": "emoji"}))
        self.assertIn("EMOJI", captured["system"])
        self.assertNotIn("JOY_TAGS", captured["system"])
        self.assertNotIn("JOY_TAGS", captured["contract"].aliases)

    def test_contract_lists_the_tag_fields_on_v5_only(self) -> None:
        contract = _suggest(COMPLETE)["_captured"]["contract"]
        self.assertTrue(set(TAG_FIELDS) <= set(contract.aliases))
        self.assertNotIn("NORMAL_TAGS", contract.aliases)


class ApplyTests(unittest.TestCase):
    def test_complete_records_insert_tags_at_the_anchored_phrase(self) -> None:
        result = _suggest(COMPLETE)
        self.assertEqual(result["emotionTexts"]["joy"], "[laughing]わあ、[cheerful]とても嬉しいです！")
        self.assertEqual(result["emotionTexts"]["anger"], "それは、[angry]見過ごせません。")
        self.assertEqual(result["emotionTexts"]["normal"], "今日はいつもどおり、落ち着いて進めましょう。")
        self.assertEqual(result["emotionTexts"]["delight"], "やった、素敵ですね。")
        self.assertEqual(result["voiceDesign"]["notes"], "語尾はやわらかく")

    def test_cut_tags_field_keeps_earlier_records_and_drops_the_cut_one(self) -> None:
        raw = "\n".join(f"{key}|{value}" for key, value in COMPLETE.items() if key not in {"ANGER_TEXT", "ANGER_TAGS", "SORROW_TEXT", "DELIGHT_TEXT"})
        raw = raw.replace("JOY_TAGS|laughing@わあ; cheerful@とても", "JOY_TAGS|laughing@わあ; cheerful@とても; angry@嬉")
        result = _suggest({}, raw=raw, partial=True)
        self.assertEqual(result["emotionTexts"]["joy"], "[laughing]わあ、[cheerful]とても嬉しいです！")

    def test_cut_tags_record_in_the_middle_is_complete_when_text_follows(self) -> None:
        raw = "JOY_TAGS|laughing@わあ; angry@嬉\nJOY_TEXT|わあ、とても嬉しいです！\nANGER_TEXT|それは、見過ごせません。"
        result = _suggest({}, raw=raw, partial=True)
        self.assertEqual(result["emotionTexts"]["joy"], "[laughing]わあ、とても[angry]嬉しいです！")

    def test_cut_text_field_is_kept_only_if_it_still_passes_the_checks(self) -> None:
        # Same rule as v4.1: a cut line that is still 5-240 characters of Japanese stays; a shorter one goes.
        raw = "AGE|20代\nBASELINE_TEXT|こんにちは。今日は穏やかにお話しします。\nJOY_TEXT|わあ、とても嬉"
        result = _suggest({}, raw=raw, partial=True)
        self.assertEqual(result["baselineText"], "こんにちは。今日は穏やかにお話しします。")
        self.assertEqual(result["emotionTexts"]["joy"], "わあ、とても嬉")
        self.assertEqual(result["voiceDesign"]["age"], "20代")
        short = _suggest({}, raw="AGE|20代\nJOY_TEXT|わあ、嬉", partial=True)
        self.assertNotIn("joy", short["emotionTexts"])

    def test_cut_quality_and_notes_keep_what_parsed(self) -> None:
        result = _suggest({}, raw="AGE|20代\nQUALITY|透明感のある、太い、ハス", partial=True)
        self.assertEqual(result["voiceDesign"]["qualities"], ["透明感のある", "太い"])
        result = _suggest({}, raw="AGE|20代\nNOTES|語尾はやわらかく、少し息を含", partial=True)
        self.assertEqual(result["voiceDesign"]["notes"], "語尾はやわらかく、少し息を含")

    def _joy_cut_response(self, ending: str) -> str:
        return (
            "BASELINE_TEXT|こんにちは。今日は穏やかにお話しします。\nJOY_TEXT|わあ、とても嬉しいです！\n"
            "JOY_TAGS|laughing@わあ; cheerful@とても; angry@嬉" + ending
        )

    def test_complete_last_tags_field_is_not_cut_by_a_trailing_newline_or_partial_next_name(self) -> None:
        full = "[laughing]わあ、[cheerful]とても[angry]嬉しいです！"
        for ending in ("\n", "\nANG", "\nANGER_TEXT", "\r\n"):
            with self.subTest(ending=ending):
                result = _suggest({}, raw=self._joy_cut_response(ending), partial=True)
                self.assertEqual(result["emotionTexts"]["joy"], full)
        result = _suggest({}, raw=self._joy_cut_response(""), partial=True)
        self.assertEqual(result["emotionTexts"]["joy"], "[laughing]わあ、[cheerful]とても嬉しいです！")

    def test_unenforced_schema_reparsed_as_pipe_rows_still_detects_the_cut(self) -> None:
        result = _suggest({}, raw=self._joy_cut_response(""), partial=True, mode="schema")
        self.assertEqual(result["emotionTexts"]["joy"], "[laughing]わあ、[cheerful]とても嬉しいです！")

    def test_leaked_brackets_and_markup_in_texts_are_stripped(self) -> None:
        cases = {
            "[喜び]わあ、とても嬉しいです！": "わあ、とても嬉しいです！",
            "[Laughing]わあ、とても嬉しいです！": "わあ、とても嬉しいです！",
            "<loud>わあ</loud>、とても嬉しいです！": "わあ、とても嬉しいです！",
            "<whisper>わあ</whisper>、とても嬉しいです！": "わあ、とても嬉しいです！",
            "（笑いながら）わあ、とても嬉しいです！": "（笑いながら）わあ、とても嬉しいです！",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(_suggest({**COMPLETE, "JOY_TEXT": text, "JOY_TAGS": "NONE"})["emotionTexts"]["joy"], expected)
        result = _suggest({**COMPLETE, "JOY_TEXT": "[喜び]わあ、とても嬉しいです！", "JOY_TAGS": "laughing@わあ"})
        self.assertEqual(result["emotionTexts"]["joy"], "[laughing]わあ、とても嬉しいです！")
        result = _suggest({**COMPLETE, "NOTES": "[soft]語尾は<b>やわらかく</b>"})
        self.assertEqual(result["voiceDesign"]["notes"], "語尾はやわらかく")

    def test_whole_line_slow_or_fast_is_dropped(self) -> None:
        for tag in ("<slow>", "<fast>"):
            with self.subTest(tag=tag):
                result = _suggest({**COMPLETE, "JOY_TAGS": f"{tag}@わあ、とても嬉しいです"})
                self.assertEqual(result["emotionTexts"]["joy"], "わあ、とても嬉しいです！")
        result = _suggest({**COMPLETE, "JOY_TAGS": "<slow>@とても嬉しい"})
        self.assertEqual(result["emotionTexts"]["joy"], "わあ、<slow>とても嬉しい</slow>です！")

    def test_prompt_forbids_wrapping_a_whole_line_in_slow_or_fast(self) -> None:
        self.assertIn("行全体を<slow>・<fast>で囲まない", voice_design_system_prompt_v5())

    def test_bad_records_are_dropped_and_the_line_is_kept(self) -> None:
        for tags in ("[喜び]@わあ", "😊@わあ", "wistful-ish thing@わあ~理由を書いた", "laughing@存在しない語句"):
            with self.subTest(tags=tags):
                result = _suggest({**COMPLETE, "JOY_TAGS": tags})
                self.assertEqual(result["emotionTexts"]["joy"], "わあ、とても嬉しいです！")

    def test_free_tag_is_not_accepted_in_voice_design(self) -> None:
        result = _suggest({**COMPLETE, "JOY_TAGS": "wistful murmur@わあ~小声のため息"})
        self.assertEqual(result["emotionTexts"]["joy"], "わあ、とても嬉しいです！")

    def test_tag_and_emoji_inside_a_text_are_stripped(self) -> None:
        result = _suggest({**COMPLETE, "JOY_TEXT": "[laughing]わあ😊、<whisper>とても</whisper>嬉しいです！", "JOY_TAGS": "NONE"})
        self.assertEqual(result["emotionTexts"]["joy"], "わあ、とても嬉しいです！")

    def test_no_tag_is_invented_when_the_model_gave_none(self) -> None:
        fields = {key: value for key, value in COMPLETE.items() if not key.endswith("_TAGS")}
        result = _suggest(fields)
        self.assertEqual(result["emotionTexts"]["joy"], "わあ、とても嬉しいです！")

    def test_english_notes_are_dropped_other_fields_kept(self) -> None:
        result = _suggest({**COMPLETE, "NOTES": "Calm and gentle voice with a slow pace"})
        self.assertNotIn("notes", result["voiceDesign"])
        self.assertEqual(result["voiceDesign"]["age"], "20代")
        self.assertIn("joy", result["emotionTexts"])

    def test_tags_without_their_text_are_ignored(self) -> None:
        fields = {key: value for key, value in COMPLETE.items() if key != "JOY_TEXT"}
        result = _suggest(fields)
        self.assertNotIn("joy", result["emotionTexts"])
        self.assertIn("anger", result["emotionTexts"])

    def test_tags_pushing_a_line_over_the_limit_keep_the_plain_line(self) -> None:
        text = "あ" * 238 + "わあ"
        result = v5_suggestion_texts({"JOY_TEXT": text, "JOY_TAGS": "laughing@わあ; cheerful@わあ"})
        self.assertEqual(result["JOY_TEXT"], text)

    def test_report_counts_dropped_records(self) -> None:
        report = TagReport()
        v5_suggestion_texts({"JOY_TEXT": "わあ、とても嬉しいです！", "JOY_TAGS": "laughing@わあ; [喜び]@とても"}, report)
        self.assertEqual((report.proposed, report.accepted), (2, 1))

    def test_legacy_pipe_output_with_tag_fields_parses_on_v5_only(self) -> None:
        raw = "JOY_TEXT|わあ、嬉しい！\nJOY_TAGS|laughing@わあ"
        self.assertNotIn("JOY_TAGS", parse_voice_design(raw) or {})
        self.assertEqual(parse_voice_design(raw, labels=set(TAG_FIELDS) | {"JOY_TEXT"})["JOY_TAGS"], "laughing@わあ")

    def test_nothing_usable_is_the_existing_502(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            _suggest({"AGE": "不明", "NOTES": "Calm voice", "JOY_TEXT": "OK", "JOY_TAGS": "laughing@OK"})
        self.assertEqual(caught.exception.status_code, 502)


class StyleNotesTests(unittest.TestCase):
    def test_prompt_separates_voice_notes_from_delivery_notes(self) -> None:
        prompt = voice_design_system_prompt_v5()
        self.assertIn("STYLE_NOTES", prompt)
        self.assertIn("年齢、性別、声の高さ、声質", prompt)

    def test_contract_lists_style_notes_on_v5_only(self) -> None:
        self.assertIn("STYLE_NOTES", _suggest(COMPLETE)["_captured"]["contract"].aliases)

    def test_style_notes_are_applied_beside_the_voice_notes(self) -> None:
        result = _suggest({**COMPLETE, "STYLE_NOTES": "ゆっくり落ち着いて、語尾をやわらかく"})
        self.assertEqual(result["voiceDesign"]["styleNotes"], "ゆっくり落ち着いて、語尾をやわらかく")
        self.assertEqual(result["voiceDesign"]["notes"], "語尾はやわらかく")

    def test_missing_style_notes_leave_the_siblings(self) -> None:
        result = _suggest(COMPLETE)
        self.assertNotIn("styleNotes", result["voiceDesign"])
        self.assertEqual(result["voiceDesign"]["notes"], "語尾はやわらかく")
        self.assertIn("joy", result["emotionTexts"])

    def test_tags_annotations_and_emoji_are_stripped_from_style_notes(self) -> None:
        result = _suggest({**COMPLETE, "STYLE_NOTES": "[whisper]ゆっくり😊話す（落ち着いて）<soft>"})
        self.assertEqual(result["voiceDesign"]["styleNotes"], "ゆっくり話す（落ち着いて）")

    def test_english_or_oversized_style_notes_are_dropped_and_siblings_kept(self) -> None:
        for bad in ("Speak slowly and calmly", "あ" * 601):
            result = _suggest({**COMPLETE, "STYLE_NOTES": bad})
            self.assertNotIn("styleNotes", result["voiceDesign"])
            self.assertEqual(result["voiceDesign"]["age"], "20代")
            self.assertEqual(result["voiceDesign"]["notes"], "語尾はやわらかく")
            self.assertIn("joy", result["emotionTexts"])

    def test_cut_style_notes_keep_what_parsed_and_the_earlier_fields(self) -> None:
        result = _suggest({}, raw="AGE|20代\nNOTES|少しかすれた声\nSTYLE_NOTES|ゆっくり落ち着いて、語尾をやわ", partial=True)
        self.assertEqual(result["voiceDesign"]["styleNotes"], "ゆっくり落ち着いて、語尾をやわ")
        self.assertEqual(result["voiceDesign"]["notes"], "少しかすれた声")

    def test_style_notes_alone_are_usable(self) -> None:
        result = _suggest({"STYLE_NOTES": "はきはきと明るく"})
        self.assertEqual(result["voiceDesign"], {"styleNotes": "はきはきと明るく"})

    def test_the_emoji_job_does_not_read_style_notes(self) -> None:
        captured: dict[str, Any] = {}

        def complete(_request: Any, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(records=[{"field": "AGE", "value": "20代"}])

        with (
            patch("server.modules.llm_completion_service.complete_records", side_effect=complete),
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/scena-voice-design-v5")),
        ):
            suggest_voice_design_completion(_request().model_copy(update={"expression_control": "emoji"}))
        self.assertNotIn("STYLE_NOTES", captured["contract"].aliases)
        self.assertNotIn("STYLE_NOTES", captured["system"])


class RouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_public_api_rejects_a_client_sent_generation(self) -> None:
        response = self.client.post(
            "/api/characters/voice-design-suggestion", json={"keywords": "穏やかな女性", "expression_control": "tags"},
        )
        self.assertEqual(response.status_code, 422, response.text)

    def test_route_drops_a_whole_line_slow_tag(self) -> None:
        def complete(_request: Any, **kwargs: Any) -> Any:
            rows = [{"field": key, "value": value} for key, value in {**COMPLETE, "JOY_TAGS": "<slow>@わあ、とても嬉しいです"}.items()]
            return SimpleNamespace(records=rows, raw_response="", mode="schema", transport=SimpleNamespace(partial=False))

        with (
            patch(CAPS, return_value={"expressionControl": "tags"}),
            patch("server.modules.llm_completion_service.complete_records", side_effect=complete),
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/scena-voice-design-v5")),
            patch("server.modules.local_llm_runtime.resolve_logical_llm_request", side_effect=lambda r: r),
        ):
            response = self.client.post("/api/characters/voice-design-suggestion", json={"keywords": "穏やかな女性"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["emotionTexts"]["joy"], "わあ、とても嬉しいです！")

    def test_route_reads_the_generation_once_at_request_start(self) -> None:
        received: list[Any] = []

        def stub(request: Any) -> dict[str, Any]:
            # The selection changing mid-job must not matter: the request already carries the generation.
            with patch(CAPS, return_value={"expressionControl": "emoji"}):
                received.append(request.expression_control)
            return {"voiceDesign": None, "baselineText": None, "emotionTexts": {}}

        with (
            patch(CAPS, return_value={"expressionControl": "tags"}),
            patch("server.modules.suggestions.suggest_voice_design_completion", side_effect=stub),
            patch("server.modules.local_llm_runtime.resolve_logical_llm_request", side_effect=lambda r: r),
        ):
            response = self.client.post("/api/characters/voice-design-suggestion", json={"keywords": "穏やかな女性"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(received, ["tags"])


if __name__ == "__main__":
    unittest.main()


class RestatementGuidanceTests(unittest.TestCase):
    SELECTS = {"age": "20代", "gender": "女性", "pitch": "低い", "qualities": ["透明感のある", "かすれた"], "style": "穏やか"}

    def test_v5_prompt_carries_the_current_selects_and_the_no_restate_rule(self) -> None:
        captured = _suggest(COMPLETE, request_fields={"current_selects": self.SELECTS})["_captured"]
        self.assertEqual(captured["user"]["current_form_selection"],
                         "現在のフォームの選択: 年齢=20代、性別=女性、声の高さ=低い、声質=透明感のある、かすれた、話し方=穏やか")
        self.assertEqual(list(captured["user"])[-1], "current_form_selection")
        self.assertIn("言い換えや繰り返しにしません", captured["system"])

    def test_v5_prompt_without_selects_still_has_the_rule_but_no_selects_line(self) -> None:
        captured = _suggest(COMPLETE)["_captured"]
        self.assertIn("言い換えや繰り返しにしません", captured["system"])
        self.assertNotIn("現在のフォームの選択:", captured["system"] + json.dumps(captured["user"], ensure_ascii=False))

    def test_partial_selects_list_only_what_is_set(self) -> None:
        captured = _suggest(COMPLETE, request_fields={"current_selects": {"pitch": "低い"}})["_captured"]
        self.assertEqual(captured["user"]["current_form_selection"], "現在のフォームの選択: 声の高さ=低い")

    def test_different_selects_send_one_cacheable_anthropic_system(self) -> None:
        bodies = []
        for selects in (None, self.SELECTS, {"pitch": "低い"}):
            captured = _suggest(COMPLETE, request_fields={"current_selects": selects})["_captured"]
            bodies.append(messages_payload({"model": "claude-sonnet-5-5", "messages": [
                {"role": "system", "content": captured["system"]},
                {"role": "user", "content": json.dumps(captured["user"], ensure_ascii=False)},
            ]}))
        self.assertEqual(len({json.dumps(body["system"], ensure_ascii=False) for body in bodies}), 1)
        self.assertEqual(bodies[0]["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("現在のフォームの選択:", bodies[1]["system"][0]["text"])
        self.assertIn("現在のフォームの選択:", bodies[1]["messages"][0]["content"])

    def test_v41_prompt_ignores_the_selects(self) -> None:
        captured: dict[str, Any] = {}

        def complete(_request: Any, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(records=[{"field": "AGE", "value": "20代"}], raw_response="", mode="schema", transport=SimpleNamespace(partial=False))

        def system_for(selects: dict[str, Any] | None) -> tuple[str, Any]:
            request = VoiceDesignSuggestionRequest(base_url="http://127.0.0.1:9999/v1", model="m", keywords="穏やかな大人の女性", current_selects=selects)
            with (
                patch("server.modules.llm_completion_service.complete_records", side_effect=complete),
                patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/scena-voice-design-v41")),
            ):
                suggest_voice_design_completion(request)
            return captured["system"], captured["user"]

        self.assertEqual(system_for(None), system_for(self.SELECTS))

    def test_request_without_the_field_still_validates(self) -> None:
        self.assertIsNone(_request().current_selects)
        self.assertEqual(_request(current_selects=self.SELECTS).current_selects.pitch, "低い")
