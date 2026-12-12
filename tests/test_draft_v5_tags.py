from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import re
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import DRAFT_JOBS, DRAFT_JOBS_LOCK, ThemeSuggestionRequest, suggest_theme_completion, DraftRequest, direct_draft_performance, generate_draft_dialogue, normalize_draft_dialogue
from server.modules.ai_direction_rows import cut_item_key
from server.modules.draft_job_state import public_draft_job
from server.modules.draft_tag_lines import clean_tag_lines, mark_cut_last_line, strip_inline_anchor
from server.modules.llm_expression_mode import cast_expression_preference

CAST = {"cast-a": {"tag_expressions": True}, "cast-b": {"tag_expressions": False}}
BAD_WORDS = re.compile(r"emoji|絵文字", re.IGNORECASE)


def _request(**overrides: Any) -> DraftRequest:
    fields: dict[str, Any] = {
        "base_url": "http://127.0.0.1:9999/v1", "model": "test-model", "character_ids": ["cast-a", "cast-b"],
        "target_minutes": 1, "theme": "雨の日の二人の会話です。", "expression_control": "tags", "cast_settings": CAST,
    }
    fields.update(overrides)
    return DraftRequest(**fields)


def _dialogue(request: DraftRequest, response: str = "A|おはよう。") -> tuple[dict[str, Any], dict[str, Any]]:
    cast_context = [
        {"cast": "A", "name": "彩", "preferences": {"tags": "許可", "priority": "standard"}},
        {"cast": "B", "name": "葵", "preferences": {"tags": "禁止", "priority": "standard"}},
    ]
    with patch("server.modules.llm_client.openai_stream_text_completion", return_value=response) as completion:
        parsed, _ = generate_draft_dialogue(
            request, cast_context=cast_context, plan={"story_bible": "テスト", "chapters": []},
            chapter={"title": "導入", "beats": ["挨拶する"]}, chapter_index=0, requested_characters=120,
            remaining_characters=120, accepted_dialogue={"lines": []}, continuity_state="", token_budget=2048,
            cast_alias_by_id={"cast-a": "A", "cast-b": "B"},
        )
    return parsed, completion.call_args.kwargs


class TagDialoguePromptTests(unittest.TestCase):
    def test_real_job_prompt_has_tag_rules_and_no_emoji_words(self) -> None:
        _, sent = _dialogue(_request())
        text = sent["system"] + json.dumps(sent["user"], ensure_ascii=False)
        self.assertIsNone(BAD_WORDS.search(text))
        self.assertIn("表情タグ演出ルール", sent["system"])
        self.assertIn("rateは行全体の基本テンポ", sent["system"])
        self.assertIn("tags=", sent["system"])
        settings = {k: v for s in sent["user"]["sections"] for k, v in s.items()}["request_settings"]
        self.assertEqual(settings["tags_enabled_by_cast"], {"A": True, "B": False})
        self.assertNotIn("emoji_enabled_by_cast", settings)

    def test_pace_rules_stay_when_every_cast_switch_is_off(self) -> None:
        request = _request(cast_settings={"cast-a": {"tag_expressions": False}, "cast-b": {"tag_expressions": False}})
        _, sent = _dialogue(request)
        self.assertIn("rateは行全体の基本テンポ", sent["system"])
        self.assertNotIn("表情タグ演出ルール", sent["system"])
        self.assertIsNone(BAD_WORDS.search(sent["system"] + json.dumps(sent["user"], ensure_ascii=False)))

    def test_schema_mode_uses_the_tags_key(self) -> None:
        with patch("server.modules.draft_dialogue._schema_stream_enabled", return_value=True):
            _, sent = _dialogue(_request())
        self.assertIn('"tags"', sent["system"])
        self.assertIsNone(BAD_WORDS.search(sent["system"]))

    def test_emoji_job_keeps_the_emoji_prompt(self) -> None:
        _, sent = _dialogue(_request(expression_control="emoji", emoji_expressions=True, cast_settings={}))
        self.assertIn("Unicode絵文字を一切出力しない", sent["system"])
        self.assertIn("emoji=NONE", sent["system"])
        self.assertNotIn("tags", sent["system"])


class V41ReferenceTextTests(unittest.TestCase):
    def test_emoji_job_reference_text_loses_the_same_v5_markup_as_the_body(self) -> None:
        raw = {"lines": [{"character_id": "A", "text": "[calm]おはよう<whisper>ね</whisper>。",
                          "integrated_direction": {"emoji": "😊@おはよう"},
                          "integrated_direction_source_text": "[calm]おはよう<whisper>ね</whisper>。"}]}
        line = normalize_draft_dialogue(raw, permitted={"cast-a"}, character_name_to_id={"A": "cast-a"}, chapter_index=0)["lines"][0]
        self.assertEqual(line["text"], "おはようね。")
        self.assertEqual(line["integrated_direction_source_text"], line["text"])


class TagDialogueParseTests(unittest.TestCase):
    def test_body_markup_and_emoji_are_cleaned_and_tags_kept(self) -> None:
        response = "NORMAL|A|[calm]おはよう😊<whisper>ね</whisper>。||tags=calm@おはよう|rate=1.0|gap=0.5|direction=静かに"
        parsed, _ = _dialogue(_request(), response)
        clean_tag_lines(parsed)
        line = parsed["lines"][0]
        self.assertEqual(line["text"], "おはようね。")
        self.assertEqual(line["integrated_direction_source_text"], "おはようね。")
        self.assertEqual(line["integrated_direction"]["tags"], "calm@おはよう")

    def test_inline_emoji_anchor_is_not_converted_on_a_tags_job(self) -> None:
        parsed, _ = _dialogue(_request(), "NORMAL|A|おはよう😊@おはよう||rate=1.0")
        line = parsed["lines"][0]
        self.assertNotIn("emoji", line.get("integrated_direction", {}))

    def test_cut_tags_record_is_flagged_and_other_cut_item_dropped(self) -> None:
        raw = "NORMAL|A|おはよう。||tags=calm@おはよう;<whisper>@おは"
        lines = [{"text": "おはよう。", "integrated_direction": {"tags": "calm@おはよう;<whisper>@おは"}}]
        mark_cut_last_line(lines, raw)
        self.assertTrue(lines[0]["integrated_tags_cut"])
        lines = [{"text": "おはよう。", "integrated_direction": {"tags": "calm@おはよう", "rate": "1."}}]
        mark_cut_last_line(lines, "NORMAL|A|おはよう。||tags=calm@おはよう|rate=1.")
        self.assertEqual(lines[0]["integrated_direction"], {"tags": "calm@おはよう"})
        self.assertNotIn("integrated_tags_cut", lines[0])
        lines = [{"text": "おはよう。", "integrated_direction": {"tags": "calm@おはよう"}}]
        mark_cut_last_line(lines, "NORMAL|A|おはよう。||tags=calm@おはよう|ra")
        self.assertNotIn("integrated_tags_cut", lines[0])

    def test_cut_item_key(self) -> None:
        self.assertEqual(cut_item_key("tags=a@line_start|rate=1."), ("tags=a@line_start|rate=1.", "rate"))
        self.assertEqual(cut_item_key("tags=a@line_start|"), ("tags=a@line_start", ""))

    def test_normalize_keeps_tag_flags_and_cleans_body_on_tags_jobs(self) -> None:
        raw = {"lines": [{"character_id": "A", "text": "[calm]おはよう😊", "integrated_tags_cut": True,
                          "integrated_direction": {"tags": "x@line_start"}}]}
        result = normalize_draft_dialogue(raw, permitted={"cast-a"}, character_name_to_id={"A": "cast-a"},
                                          chapter_index=0)
        self.assertEqual(result["lines"][0]["text"], "おはよう")
        self.assertTrue(result["lines"][0]["integrated_tags_cut"])


def _perform(request: DraftRequest, lines: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    patched: dict[str, Any] = {}
    with (
        patch("server.modules.draft_job_state.begin_draft_llm_call"),
        patch("server.modules.draft_job_state.update_draft_job", side_effect=lambda _id, **kw: patched.update(kw)),
    ):
        scenes = direct_draft_performance(
            request, job_id="job-t7", cast_context=[{"cast": "A", "name": "彩"}, {"cast": "B", "name": "葵"}],
            chapter={"title": "導入"}, dialogue={"lines": lines}, lookahead_lines=[],
            cast_alias_by_id={"cast-a": "A", "cast-b": "B"}, prior_performance_state="", token_budget=2048,
            debug_directory=Path("/tmp"), chapter_index=0, allow_llm_fallback=False,
        )
    return scenes[0]["lines"], patched


def _line(index: int, cast: str, text: str, values: dict[str, str], **extra: Any) -> dict[str, Any]:
    return {"line_id": f"C001L00{index}", "character_id": cast, "text": text, "integrated_direction": values,
            "integrated_direction_source_text": text, "integrated_direction_attempted": True,
            "integrated_direction_origin": f"R{index}", "integrated_direction_next_origin": f"R{index + 1}", **extra}


class TagPerformanceTests(unittest.TestCase):
    def test_on_cast_gets_tags_and_off_cast_does_not_with_siblings_kept(self) -> None:
        lines = [
            _line(1, "cast-a", "おはようございます。", {"tags": "calm@おはよう;[ささやき]@おはよう;shy@存在しない", "rate": "1.1", "gap": "0.5", "direction": "静かに"}),
            _line(2, "cast-b", "今日は雨ですね。", {"tags": "calm@おはよう", "rate": "0.9", "gap": "0.6", "direction": "穏やかに"}),
        ]
        directed, job = _perform(_request(), lines)
        self.assertEqual(directed[0]["text"], "[calm]おはようございます。")
        self.assertEqual((directed[0]["speechRate"], directed[0]["gapSeconds"], directed[0]["stageDirection"]), (1.1, 0.5, "静かに"))
        self.assertEqual(directed[1]["text"], "今日は雨ですね。")
        self.assertEqual(directed[1]["speechRate"], 0.9)
        self.assertEqual(job["integratedTagProposals"], 3)
        self.assertEqual(job["integratedTagAccepted"], 1)
        self.assertEqual(job["freeTagCount"], 0)

    def test_cut_last_tag_record_is_dropped_but_line_fields_apply(self) -> None:
        lines = [_line(1, "cast-a", "おはようございます。", {"tags": "calm@おはよう;<whisper>@おはよ", "rate": "1.1"}, integrated_tags_cut=True)]
        directed, _ = _perform(_request(), lines)
        self.assertEqual(directed[0]["text"], "[calm]おはようございます。")
        self.assertEqual(directed[0]["speechRate"], 1.1)

    def test_free_tags_are_counted(self) -> None:
        lines = [_line(1, "cast-a", "おはようございます。", {"tags": "mumbling to herself@line_start~独り言のように"})]
        directed, job = _perform(_request(), lines)
        self.assertEqual(directed[0]["text"], "[mumbling to herself]おはようございます。")
        self.assertEqual(job["freeTagCount"], 1)

    def test_emoji_job_ignores_tags_and_has_no_tag_metrics(self) -> None:
        request = _request(expression_control="emoji", emoji_expressions=True, cast_settings={})
        lines = [_line(1, "cast-a", "おはようございます。", {"tags": "calm@おはよう", "rate": "1.1"})]
        directed, job = _perform(request, lines)
        self.assertEqual(directed[0]["text"], "おはようございます。")
        self.assertNotIn("freeTagCount", job)

    def test_fallback_pass_prompt_asks_for_tags_and_names_no_emoji(self) -> None:
        dialogue = [{"line_id": "C001L001", "character_id": "cast-a", "text": "おはよう。"},
                    {"line_id": "C001L002", "character_id": "cast-b", "text": "うん。"}]
        context = [{"cast": "A", "name": "彩", "preferences": {"tags": "許可"}}, {"cast": "B", "name": "葵", "preferences": {"tags": "禁止"}}]
        with (
            patch("server.modules.draft_job_state.begin_draft_llm_call"),
            patch("server.modules.draft_job_state.update_draft_job"),
            patch("server.modules.llm_client.openai_stream_text_completion",
                  return_value="L1|tags=calm@おはよう|rate=1.0|gap=0.7|direction=明るく\nL2|rate=1.0|gap=0.7|direction=静かに") as completion,
        ):
            scenes = direct_draft_performance(
                _request(), job_id="job-t7b", cast_context=context, chapter={"title": "導入"},
                dialogue={"lines": dialogue}, lookahead_lines=[], cast_alias_by_id={"cast-a": "A", "cast-b": "B"},
                prior_performance_state="", token_budget=2048, debug_directory=Path("/tmp"), chapter_index=0,
            )
        sent = completion.call_args.kwargs
        text = sent["system"] + json.dumps(sent["user"], ensure_ascii=False)
        self.assertIsNone(BAD_WORDS.search(text))
        self.assertIn("表情タグ演出ルール", sent["system"])
        self.assertIn("表情タグ=許可", text)
        self.assertEqual(scenes[0]["lines"][0]["text"], "[calm]おはよう。")
        self.assertEqual(scenes[0]["lines"][1]["text"], "うん。")


class BaseDeliveryDraftTests(unittest.TestCase):
    def test_a_valid_base_lands_on_the_new_line_and_the_siblings_stay(self) -> None:
        lines = [_line(1, "cast-a", "おはようございます。", {"tags": "calm@line_start", "base": "calm, deadpan", "rate": "1.1", "gap": "0.5", "direction": "静かに"})]
        directed, _ = _perform(_request(), lines)
        self.assertEqual(directed[0]["baseDelivery"], ["calm", "deadpan"])
        self.assertEqual((directed[0]["text"], directed[0]["speechRate"]), ("[calm]おはようございます。", 1.1))

    def test_an_unusable_base_leaves_the_field_absent_and_the_line_kept(self) -> None:
        for value in ("soft breathy giggle", "怒って", "none", ""):
            directed, _ = _perform(_request(), [_line(1, "cast-a", "おはようございます。", {"base": value, "rate": "1.1", "gap": "0.5", "direction": "静かに"})])
            self.assertNotIn("baseDelivery", directed[0], value)
            self.assertEqual(directed[0]["speechRate"], 1.1)

    def test_an_off_cast_and_an_emoji_job_get_no_base(self) -> None:
        directed, _ = _perform(_request(), [_line(1, "cast-b", "今日は雨ですね。", {"base": "calm", "rate": "0.9"})])
        self.assertNotIn("baseDelivery", directed[0])
        emoji = _request(expression_control="emoji", cast_settings={"cast-a": {"emoji_expressions": False}})
        directed, _ = _perform(emoji, [_line(1, "cast-a", "おはよう。", {"base": "calm", "rate": "1.1"})])
        self.assertNotIn("baseDelivery", directed[0])

    def test_a_cut_last_base_item_is_dropped(self) -> None:
        lines = [{"text": "おはよう。", "integrated_direction": {"rate": "1.1", "base": "cal"}}]
        mark_cut_last_line(lines, "A|おはよう。||rate=1.1|base=cal")
        self.assertEqual(lines[0]["integrated_direction"], {"rate": "1.1"})

    def test_the_dialogue_asks_for_the_base_as_a_line_start_tag_on_a_tags_job_only(self) -> None:
        # 2026-12-11 (owner): no base field; the whole-line delivery is a line-start tag the app lifts into the base.
        with patch("server.modules.draft_dialogue._schema_stream_enabled", return_value=True):
            _, sent = _dialogue(_request())
        self.assertIn("text、tags、rate", sent["system"])
        self.assertNotIn("、base、", sent["system"])
        self.assertIn("calm, deadpan@line_start", sent["system"])
        self.assertIn("cheerful, animated", sent["system"])
        _, legacy = _dialogue(_request())
        self.assertIn("tags=calm@line_start|rate=1.00", legacy["system"])
        self.assertNotIn("base=", legacy["system"])
        _, sent = _dialogue(_request(expression_control="emoji", emoji_expressions=True, cast_settings={}))
        self.assertNotIn("base", sent["system"])


class LineStartDeliveryDraftTests(unittest.TestCase):
    def test_a_line_start_delivery_tag_becomes_the_base_and_leaves_the_text(self) -> None:
        directed, _ = _perform(_request(), [_line(1, "cast-a", "なになに？", {"tags": "delighted@line_start", "rate": "1.1"})])
        self.assertEqual(directed[0]["baseDelivery"], ["delighted"])
        self.assertEqual((directed[0]["text"], directed[0]["speechRate"]), ("なになに？", 1.1))

    def test_the_ai_base_wins_and_the_tag_stays_in_the_text(self) -> None:
        directed, _ = _perform(_request(), [_line(1, "cast-a", "なになに？", {"tags": "delighted@line_start", "base": "calm"})])
        self.assertEqual((directed[0]["baseDelivery"], directed[0]["text"]), (["calm"], "[delighted]なになに？"))

    def test_a_mid_line_or_sound_tag_never_moves(self) -> None:
        directed, _ = _perform(_request(), [_line(1, "cast-a", "なになに？", {"tags": "delighted@なにな;soft exhale@line_end"})])
        self.assertNotIn("baseDelivery", directed[0])
        self.assertIn("[delighted]", directed[0]["text"])


class BaseDeliveryDraftPathTests(unittest.TestCase):
    """The production path of the AI draft: generate_draft_dialogue -> normalize_draft_dialogue -> direct_draft_performance."""

    def _through_the_job_path(self, response: str) -> list[dict[str, Any]]:
        parsed, _ = _dialogue(_request(), response)
        permitted = {"cast-a", "cast-b"}
        raw = {**parsed, "lines": [{**line, "character_id": {"A": "cast-a", "B": "cast-b"}.get(line["character_id"], line["character_id"])} for line in parsed["lines"]]}
        dialogue = normalize_draft_dialogue(raw, permitted=permitted, character_name_to_id={}, chapter_index=0)
        directed, _ = _perform(_request(), dialogue["lines"])
        return directed

    def test_a_pipe_response_base_reaches_the_new_line(self) -> None:
        directed = self._through_the_job_path("NORMAL|A|おはよう。||tags=NONE|base=calm, deadpan|rate=1.1|gap=0.5|direction=静かに")
        self.assertEqual(directed[0]["baseDelivery"], ["calm", "deadpan"])
        self.assertEqual(directed[0]["speechRate"], 1.1)

    def test_a_line_start_tag_equal_to_the_pipe_base_is_not_repeated_in_the_text(self) -> None:
        directed = self._through_the_job_path("NORMAL|A|おはよう。||tags=calm@line_start|base=calm|rate=1.1|gap=0.5|direction=静かに")
        self.assertEqual(directed[0]["baseDelivery"], ["calm"])
        self.assertEqual(directed[0]["text"], "おはよう。")

    def test_an_unusable_pipe_base_keeps_the_line_without_one(self) -> None:
        directed = self._through_the_job_path("NORMAL|A|おはよう。||base=怒って|rate=1.1|gap=0.5|direction=静かに")
        self.assertNotIn("baseDelivery", directed[0])
        self.assertEqual(directed[0]["speechRate"], 1.1)

    def test_a_schema_record_base_is_kept_on_a_tags_job_only(self) -> None:
        from server.modules.draft_dialogue import _schema_dialogue

        record = {"speaker": "A", "text": "おはよう。", "tags": None, "base": "calm", "rate": "1.0", "gap": "0.5", "direction": "静かに"}
        tags_values = _schema_dialogue((record,), tags=True)["lines"][0]["integrated_direction"]
        self.assertEqual(tags_values["base"], "calm")
        self.assertNotIn("base", _schema_dialogue((record,))["lines"][0]["integrated_direction"])


class TagCastContextTests(unittest.TestCase):
    def test_cast_preference_follows_the_generation(self) -> None:
        settings = _request().cast_settings["cast-a"]
        self.assertEqual(cast_expression_preference(_request(), "cast-a", settings), {"tags": "許可", "tag_kinds": "表情"})
        self.assertEqual(cast_expression_preference(_request(), "cast-b", settings), {"tags": "禁止"})
        emoji = _request(expression_control="emoji", cast_settings={"cast-a": {"emoji_expressions": True}})
        self.assertEqual(cast_expression_preference(emoji, "cast-a", emoji.cast_settings["cast-a"]), {"emoji": "許可"})

    def test_public_job_exposes_free_tag_count_only_when_set(self) -> None:
        self.assertEqual(public_draft_job({"id": "j", "freeTagCount": 2, "expressionControl": "tags"})["freeTagCount"], 2)
        self.assertNotIn("freeTagCount", public_draft_job({"id": "j", "expressionControl": "emoji"}))


class TagReviewFixTests(unittest.TestCase):
    def test_json_stream_cut_after_complete_rows_keeps_every_field(self) -> None:
        rows = [{"speaker": "A", "text": f"こんにちは{n}。", "tags": "calm@line_start", "rate": "1.0", "gap": "0.5",
                 "direction": "元気に", "cue": None, "source": "D1.1"} for n in range(3)]

        def stream(*_args: Any, **kwargs: Any) -> None:
            kwargs["on_records"](rows)
            raise ConnectionError("dropped")

        request = _request()
        with patch("server.modules.llm_completion_service.complete_records", side_effect=stream):
            parsed, reason = generate_draft_dialogue(
                request, cast_context=[{"cast": "A", "name": "彩"}], plan={"story_bible": "t", "chapters": []},
                chapter={"title": "導入", "beats": ["D1.1|挨拶する"]}, chapter_index=0, requested_characters=120,
                remaining_characters=120, accepted_dialogue={"lines": []}, continuity_state="", token_budget=2048,
                cast_alias_by_id={"cast-a": "A", "cast-b": "B"},
            )
        self.assertIn("interrupted", reason or "")
        self.assertEqual(len(parsed["lines"]), 3)
        last = parsed["lines"][-1]
        self.assertEqual(last["integrated_direction"]["direction"], "元気に")
        self.assertNotIn("integrated_tags_cut", last)

    def test_leaked_inline_mark_and_phrase_are_removed_from_the_body(self) -> None:
        for leaked in ("そうだね😊@そうだね", "そうだね[calm]@そうだね", "そうだね<whisper>@そうだね"):
            parsed, _ = _dialogue(_request(), f"NORMAL|A|{leaked}||rate=1.0")
            clean_tag_lines(parsed)
            self.assertEqual(parsed["lines"][0]["text"], "そうだね", leaked)
        self.assertEqual(strip_inline_anchor("連絡は a@b.com まで"), "連絡は a@b.com まで")
        emoji_job = _request(expression_control="emoji", emoji_expressions=True, cast_settings={})
        parsed, _ = _dialogue(emoji_job, "NORMAL|A|そうだね😊@そうだね||rate=1.0")
        self.assertEqual(parsed["lines"][0]["text"], "そうだね")
        self.assertEqual(parsed["lines"][0]["integrated_direction"]["emoji"], "😊@そうだね")

    def test_dangling_tag_fragment_at_a_truncated_end_is_stripped(self) -> None:
        for tail in ("[cal", "<whisp", "[", "</"):
            parsed = {"_partial": True, "lines": [{"text": "一行目。", "character_id": "A"},
                                                  {"text": f"二行目です{tail}", "character_id": "A"}]}
            clean_tag_lines(parsed)
            self.assertEqual(parsed["lines"][1]["text"], "二行目です", tail)
        parsed = {"_partial": False, "lines": [{"text": "二行目です[cal"}]}
        clean_tag_lines(parsed)
        self.assertEqual(parsed["lines"][0]["text"], "二行目です[cal")

    def test_tag_metrics_accumulate_over_chapters_and_skip_discarded_text(self) -> None:
        with DRAFT_JOBS_LOCK:
            DRAFT_JOBS["job-t7"] = {}

        def update(_id: str, **kw: Any) -> None:
            with DRAFT_JOBS_LOCK:
                DRAFT_JOBS["job-t7"].update(kw)

        try:
            for _ in range(3):
                lines = [_line(1, "cast-a", "おはよう。", {"tags": "mumbling to herself@line_start~独り言"})]
                with (
                    patch("server.modules.draft_job_state.begin_draft_llm_call"),
                    patch("server.modules.draft_job_state.update_draft_job", side_effect=update),
                ):
                    direct_draft_performance(
                        _request(), job_id="job-t7", cast_context=[{"cast": "A", "name": "彩"}],
                        chapter={"title": "c"}, dialogue={"lines": lines}, lookahead_lines=[],
                        cast_alias_by_id={"cast-a": "A", "cast-b": "B"}, prior_performance_state="",
                        token_budget=2048, debug_directory=Path("/tmp"), chapter_index=0, allow_llm_fallback=False)
            self.assertEqual(DRAFT_JOBS["job-t7"]["freeTagCount"], 3)
            self.assertEqual(DRAFT_JOBS["job-t7"]["integratedTagAccepted"], 3)
            stale = _line(1, "cast-a", "おはよう。", {"tags": "mumbling to herself@line_start~独り言"})
            stale["integrated_direction_source_text"] = "別の本文。"
            with (
                patch("server.modules.draft_job_state.begin_draft_llm_call"),
                patch("server.modules.draft_job_state.update_draft_job", side_effect=update),
            ):
                direct_draft_performance(
                    _request(), job_id="job-t7", cast_context=[{"cast": "A", "name": "彩"}],
                    chapter={"title": "c"}, dialogue={"lines": [stale]}, lookahead_lines=[],
                    cast_alias_by_id={"cast-a": "A", "cast-b": "B"}, prior_performance_state="",
                    token_budget=2048, debug_directory=Path("/tmp"), chapter_index=0, allow_llm_fallback=False)
            self.assertEqual(DRAFT_JOBS["job-t7"]["freeTagCount"], 3)
        finally:
            with DRAFT_JOBS_LOCK:
                DRAFT_JOBS.pop("job-t7", None)


class TagContextTests(unittest.TestCase):
    def test_theme_suggestion_context_has_no_emoji_preference_on_tags_jobs(self) -> None:
        request = ThemeSuggestionRequest(
            base_url="http://127.0.0.1:9999/v1", model="test-model", character_ids=["cast-a"], theme="雨の駅で再会する。",
            expression_control="tags", cast_settings={"cast-a": {"emoji_expressions": True, "tag_expressions": True}},
        )
        project = {"characters": [{"id": "cast-a", "name": "彩", "profile": "慎重",
                                   "profileDetails": {"relationships": "幼なじみ", "castRelations": {}}}]}
        captured: dict[str, Any] = {}

        def completion(*_args: Any, **kwargs: Any) -> str:
            captured.update(kwargs)
            return "梅雨の夕方、駅で再会する。"

        with (
            patch("server.modules.project_repository.read_project", return_value=project),
            patch("server.modules.llm_client.openai_text_completion", side_effect=completion),
        ):
            suggest_theme_completion(request)
        text = captured["system"] + json.dumps(captured["user"], ensure_ascii=False)
        self.assertIsNone(BAD_WORDS.search(text))

    def test_real_cast_context_carries_tags_not_emoji_on_a_tags_job(self) -> None:
        from server.app import draft_cast_context
        character = {"id": "cast-a", "name": "彩", "profile": "慎重", "profileDetails": {}}
        context = draft_cast_context([character], cast_alias_by_id={"cast-a": "A"}, request=_request())
        self.assertEqual(context[0]["preferences"]["tags"], "許可")
        self.assertNotIn("emoji", context[0]["preferences"])


if __name__ == "__main__":
    unittest.main()
