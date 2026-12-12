from __future__ import annotations

import scena_test_isolation  # noqa: F401
from functools import partial
import json
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from direction_fixtures import direction_request, direction_row
from server.app import AiDirectionRequest, DRAFT_JOBS, DRAFT_JOBS_LOCK, run_ai_direction
from server.modules.ai_direction import _apply_removals, _performance_patch
from server.modules.ai_direction_prompt import build_direction_prompt
from server.modules.ai_direction_tags import tag_row_flags
from server.modules.direction_fields import parse_direction_values
from server.modules.expression_vocabulary import SCOPE_TAGS
from server.modules.llm_tag_policy import TagReport

CAST = {"cast-a": {"tag_expressions": True}, "cast-b": {"tag_expressions": False}}


_request = partial(
    direction_request, line_ids=["line-a", "line-b"], cast_settings=CAST, sound_tags=True, scope_tags=True
)


def _row(text: str = "おはようございます。今日もよろしくね。", cast: str = "cast-a", alias: str = "L1") -> dict[str, Any]:
    return direction_row(alias=alias, character_id=cast, text=text)


class TagDirectionPatchTests(unittest.TestCase):
    def test_valid_records_apply_with_rate_gap_direction(self) -> None:
        values = parse_direction_values(["tags=calm@おはよう;<whisper>@よろしくね", "rate=1.1", "gap=0.5", "direction=静かに"])
        patch_ = _performance_patch(_request(), _row(), values, set())
        self.assertEqual(patch_["text"], "[calm]おはようございます。今日も<whisper>よろしくね</whisper>。")
        self.assertEqual((patch_["speechRate"], patch_["gapSeconds"], patch_["stageDirection"]), (1.1, 0.5, "静かに"))

    def test_one_bad_record_keeps_its_siblings(self) -> None:
        report = TagReport()
        values = {"tags": "calm@おはよう;[ささやき]@おはよう;gentle@存在しない語;shy@よろしくね", "rate": "1.0"}
        patch_ = _performance_patch(_request(), _row(), values, set(), tag_report=report)
        self.assertEqual(patch_["text"], "[calm]おはようございます。今日も[shy]よろしくね。")
        self.assertEqual(patch_["speechRate"], 1.0)
        self.assertEqual(report.accepted, 2)

    def test_truncated_last_record_is_dropped_but_siblings_apply(self) -> None:
        values = {"tags": "calm@おはよう;<whisper>@よろし", "rate": "0.9"}
        patch_ = _performance_patch(_request(), _row(), values, set(), tags_complete=False)
        self.assertEqual(patch_["text"], "[calm]おはようございます。今日もよろしくね。")
        self.assertEqual(patch_["speechRate"], 0.9)

    def test_cast_off_gets_no_tags_but_rate_and_gap(self) -> None:
        values = {"tags": "calm@おはよう", "rate": "1.2", "gap": "0.4", "direction": "明るく"}
        patch_ = _performance_patch(_request(), _row(cast="cast-b"), values, set())
        self.assertNotIn("text", patch_)
        self.assertEqual((patch_["speechRate"], patch_["gapSeconds"]), (1.2, 0.4))

    def test_overwrite_off_keeps_a_line_that_already_has_tags(self) -> None:
        row = _row("[calm]おはよう。")
        patch_ = _performance_patch(_request(), row, {"tags": "shy@line_start", "rate": "1.0"}, set())
        self.assertNotIn("text", patch_)
        self.assertEqual(patch_["speechRate"], 1.0)

    def test_overwrite_on_replaces_existing_tags(self) -> None:
        row = _row("[calm]おはよう<soft>ね</soft>。")
        patch_ = _performance_patch(_request(overwrite_existing=True), row, {"tags": "shy@おはよう"}, set())
        self.assertEqual(patch_["text"], "[shy]おはようね。")

    def test_overwrite_on_keeps_existing_tags_when_nothing_valid_arrives(self) -> None:
        row = _row("[calm]おはよう。")
        patch_ = _performance_patch(_request(overwrite_existing=True), row, {"tags": "nonsense", "rate": "1.0"}, set())
        self.assertNotIn("text", patch_)

    def test_direction_markup_and_emoji_are_stripped(self) -> None:
        patch_ = _performance_patch(_request(), _row(), {"direction": "[calm]明るく😊<whisper>話す</whisper>"}, set())
        self.assertEqual(patch_["stageDirection"], "明るく話す")

    def test_emoji_field_is_ignored_on_a_tags_job(self) -> None:
        request = _request(emoji_expressions=True, allowed_emojis=["😊"])
        patch_ = _performance_patch(request, _row(), {"emoji": "😊@おはよう", "rate": "1.0"}, {"😊"})
        self.assertNotIn("text", patch_)
        self.assertEqual(patch_["speechRate"], 1.0)

    def test_tags_field_is_ignored_on_an_emoji_job(self) -> None:
        request = AiDirectionRequest(line_ids=["line-a"], tag_expressions=True, cast_settings={"cast-a": {"tag_expressions": True}})
        patch_ = _performance_patch(request, _row(), {"tags": "calm@おはよう", "rate": "1.0"}, set())
        self.assertNotIn("text", patch_)
        self.assertEqual(patch_["speechRate"], 1.0)

    def test_emoji_job_direction_loses_v5_markup(self) -> None:
        request = AiDirectionRequest(line_ids=["line-a"])
        patch_ = _performance_patch(request, _row(), {"direction": "[calm]静かに"}, set())
        self.assertEqual(patch_["stageDirection"], "静かに")

    def test_removal_strips_tag_markup_only_and_keeps_foreign_emoji(self) -> None:
        line = {"text": "[calm]<whisper>おはよう</whisper>😊。"}
        request = _request(remove_tag_expressions=True, remove_sound_tags=True, remove_scope_tags=True,
                           tag_expressions=False, sound_tags=False, scope_tags=False)
        changed = _apply_removals(line, request)
        self.assertTrue(changed)
        self.assertEqual(line["text"], "おはよう😊。")

    def test_tag_removal_is_ignored_on_an_emoji_job(self) -> None:
        line = {"text": "[calm]おはよう"}
        request = AiDirectionRequest(line_ids=["line-a"], remove_tag_expressions=True)
        self.assertFalse(_apply_removals(line, request))
        self.assertEqual(line["text"], "[calm]おはよう")


class RedundantTagTests(unittest.TestCase):
    def test_leading_tag_equal_to_the_proposed_base_is_dropped_and_other_tags_stay(self) -> None:
        values = {"tags": "wistful@line_start;shy@よろしくね", "base": "wistful"}
        patch_ = _performance_patch(_request(), _row(), values, set())
        self.assertEqual(patch_["baseDelivery"], ["wistful"])
        self.assertEqual(patch_["text"], "おはようございます。今日も[shy]よろしくね。")

    def test_leading_tag_equal_to_the_kept_current_base_is_dropped(self) -> None:
        row = {**_row(), "baseDelivery": ["wistful"]}
        patch_ = _performance_patch(_request(), row, {"tags": "wistful@line_start;shy@よろしくね"}, set())
        self.assertEqual(patch_["text"], "おはようございます。今日も[shy]よろしくね。")

    def test_a_different_leading_tag_stays_with_the_base(self) -> None:
        patch_ = _performance_patch(_request(), _row(), {"tags": "calm@line_start", "base": "wistful"}, set())
        self.assertEqual(patch_["text"], "[calm]おはようございます。今日もよろしくね。")

    def test_adjacent_identical_tags_keep_one_and_separated_ones_stay(self) -> None:
        from server.modules.tag_duplicates import collapse_adjacent_repeats

        self.assertEqual(collapse_adjacent_repeats("[calm][calm]あ[soft chuckle][soft chuckle][soft chuckle]い"), "[calm]あ[soft chuckle]い")
        self.assertEqual(collapse_adjacent_repeats("[laugh]あ[laugh]い"), "[laugh]あ[laugh]い")
        self.assertEqual(collapse_adjacent_repeats("[calm][shy][calm]あ"), "[calm][shy][calm]あ")

    def test_comma_and_spacing_differences_do_not_hide_a_duplicate(self) -> None:
        from server.modules.tag_duplicates import collapse_adjacent_repeats, without_redundant_tags

        self.assertEqual(without_redundant_tags("[calm,deadpan]あ", ["calm", "deadpan"]), "あ")
        self.assertEqual(without_redundant_tags("[calm ,  deadpan]あ", ["calm", "deadpan"]), "あ")
        self.assertEqual(collapse_adjacent_repeats("[calm,deadpan][calm, deadpan]あ"), "[calm,deadpan]あ")
        self.assertEqual(without_redundant_tags("[calm, deadpan]あ", ["calm"]), "[calm, deadpan]あ")

    def test_whitespace_between_duplicates_and_before_a_leading_tag(self) -> None:
        from server.modules.tag_duplicates import collapse_adjacent_repeats, without_redundant_tags

        self.assertEqual(collapse_adjacent_repeats("[calm] [calm]あ"), "[calm]あ")
        self.assertEqual(collapse_adjacent_repeats("[calm]  [shy] [shy]\n[calm]あ"), "[calm]  [shy]\n[calm]あ")
        self.assertEqual(without_redundant_tags("[calm] [calm]あ", ["calm"]), "あ")
        self.assertEqual(collapse_adjacent_repeats("[shy]　\t [shy]あ"), "[shy]あ")
        self.assertEqual(collapse_adjacent_repeats("[shy]\n[shy]あ"), "[shy]\n[shy]あ")
        self.assertEqual(without_redundant_tags(" [wistful] いい天気", ["wistful"]), "いい天気")
        self.assertEqual(without_redundant_tags("[calm] あ [calm]い", None), "[calm] あ [calm]い")
        self.assertEqual(without_redundant_tags("[shy][wistful]あ", ["wistful"]), "[shy][wistful]あ")

    def test_repeated_emoji_survive_on_the_v41_path(self) -> None:
        from server.modules.tag_duplicates import without_redundant_tags

        self.assertEqual(without_redundant_tags("😊😊😊あ😊😊", None), "😊😊😊あ😊😊")


class TagDirectionPromptTests(unittest.TestCase):
    def _prompt(self, **overrides: Any) -> tuple[str, str]:
        request = _request(**overrides)
        rows = [{**_row(cast=cast, alias=f"L{index}"), **tag_row_flags(request, cast)}
                for index, cast in enumerate(("cast-a", "cast-b"), 1)]
        system, user = build_direction_prompt(request, rows, [], [], [])
        return system, json.dumps(user, ensure_ascii=False)

    def test_v5_prompt_explains_that_rate_works_in_bands(self) -> None:
        system, user = self._prompt()
        prompt = system + user
        self.assertIn("rateは段階で効く：0.9未満はゆっくり、0.9〜1.3は普通の速さ", prompt)
        self.assertIn("0.80や1.35のように段階をまたぐ値", prompt)  # 0.8 / 1.4 kept inside the default 0.70-1.35 range
        v41_system, v41_user = build_direction_prompt(_request(expression_control="emoji"), [_row(cast="cast-a", alias="L1")], [], [], [])
        self.assertNotIn("段階で効く", v41_system + json.dumps(v41_user, ensure_ascii=False))

    def test_prompt_asks_for_tags_and_marks_rows(self) -> None:
        system, user = self._prompt()
        self.assertIn("tags", system)
        self.assertIn("表情タグ=許可", user)
        self.assertIn("表情タグ=禁止", user)

    def test_prompt_has_no_generation_words_and_names_every_scope(self) -> None:
        system, user = self._prompt()
        text = (system + user).lower()
        for word in ("v5", "generation", "emoji", "絵文字"):
            self.assertNotIn(word, text)
        for scope in SCOPE_TAGS:
            self.assertIn(scope, text)
        self.assertIn("calm", text)
        self.assertIn("落ち着いて", text)

    def test_prompt_never_names_excluded_vocabulary(self) -> None:
        system, user = self._prompt()
        for word in ("moan", "orgasm", "kiss", "lick", "erotic", "lewd", "whimper"):
            self.assertNotIn(word, (system + user).lower())

    def test_prompt_states_pace_and_voice_rules(self) -> None:
        system, _ = self._prompt()
        self.assertIn("<slow>", system)
        self.assertIn("ト書き", system)

    def test_prompt_omits_the_vocabulary_but_keeps_pace_rules_when_no_cast_has_tags(self) -> None:
        rows = [{**_row(), "tag_allowed": False}, {**_row(cast="cast-b", alias="L2"), "tag_allowed": False}]
        system, _ = build_direction_prompt(_request(), rows, [], [], [])
        self.assertNotIn("whisper", system)
        self.assertIn("基本テンポ", system)
        self.assertIn("声そのものの説明はしない", system)
        self.assertNotIn("tags", system.split("使う項目は")[1].split("だけ")[0])

    def test_job_level_tag_item_off_removes_tags_from_the_prompt(self) -> None:
        request = _request(tag_expressions=False, sound_tags=False, scope_tags=False)
        rows = [{**_row(), **tag_row_flags(request, "cast-a")}]
        system, user = build_direction_prompt(request, rows, [], [], [])
        self.assertNotIn("whisper", system)
        self.assertNotIn("表情タグの挿入", json.dumps(user, ensure_ascii=False))


class TagDirectionJobTests(unittest.TestCase):
    def _run(self, response: str, text: str = "おはようございます。", **overrides: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        return self._run_job(response, text, **overrides)[:2]

    def _run_job(self, response: str, text: str = "おはようございます。", *, first_line: dict[str, Any] | None = None, **overrides: Any) -> tuple[dict[str, Any], dict[str, Any], Any]:
        project: dict[str, Any] = {
            "scenes": [{"lines": [
                {"id": "line-a", "characterId": "cast-a", "text": text, "takes": [], **(first_line or {})},
                {"id": "line-b", "characterId": "cast-b", "text": "こんにちは。", "takes": []},
            ]}],
            "characters": [{"id": "cast-a", "name": "彩"}, {"id": "cast-b", "name": "葵"}],
        }
        job_id = "ai_direction_v5_test"
        with DRAFT_JOBS_LOCK:
            DRAFT_JOBS[job_id] = {"id": job_id, "status": "planning", "cancelRequested": False}
        try:
            with (
                patch("server.modules.project_repository.read_project", return_value=project),
                patch("server.modules.project_repository.write_project"),
                patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/ai-direction-v5-debug")),
                patch("server.modules.llm_client.openai_stream_text_completion", return_value=response) as completion,
            ):
                run_ai_direction(job_id, _request(**overrides))
            with DRAFT_JOBS_LOCK:
                return project, dict(DRAFT_JOBS[job_id]), completion
        finally:
            with DRAFT_JOBS_LOCK:
                DRAFT_JOBS.pop(job_id, None)

    def test_job_applies_tags_and_counts_free_tags(self) -> None:
        response = "L1|tags=calm@おはよう;rainy mood@おはよう~雨の朝の気配|rate=1.1|direction=静かに\nL2|tags=shy@おはよう|rate=1.0"
        project, job = self._run(response)
        lines = project["scenes"][0]["lines"]
        self.assertEqual(lines[0]["text"], "[calm][rainy mood]おはようございます。")
        self.assertEqual(lines[1]["text"], "こんにちは。")
        self.assertEqual(lines[1]["speechRate"], 1.0)
        self.assertEqual(job["status"], "completed")
        self.assertTrue(job["message"].endswith("（自由タグ1件）"))

    def test_job_sets_the_base_next_to_the_tags_and_a_line_with_a_base_is_untouched_without_overwrite(self) -> None:
        response = "L1|base=calm|rate=1.1\nL2|base=deadpan|rate=1.0"
        project, _ = self._run(response)
        lines = project["scenes"][0]["lines"]
        self.assertEqual((lines[0]["baseDelivery"], lines[0]["speechRate"]), (["calm"], 1.1))
        self.assertNotIn("baseDelivery", lines[1])  # the cast switch of cast-b is off
        project, _ = self._run("L1|base=deadpan|rate=1.1", first_line={"baseDelivery": ["calm"]})
        self.assertEqual(project["scenes"][0]["lines"][0]["baseDelivery"], ["calm"])
        project, _ = self._run("L1|base=deadpan|rate=1.1", first_line={"baseDelivery": ["calm"]}, overwrite_existing=True)
        self.assertEqual(project["scenes"][0]["lines"][0]["baseDelivery"], ["deadpan"])

    def test_a_changed_base_marks_the_line_for_regeneration(self) -> None:
        _, job = self._run("L1|base=deadpan", first_line={"baseDelivery": ["calm"], "takes": [{"id": "take-1"}]}, overwrite_existing=True)
        self.assertEqual(job["renderLineIds"], ["line-a"])
        _, job = self._run("L1|base=calm", first_line={"baseDelivery": ["calm"], "takes": [{"id": "take-1"}]}, overwrite_existing=True)
        self.assertEqual(job["renderLineIds"], [])

    def test_a_malformed_stored_base_counts_as_unset_when_proposing_and_applying(self) -> None:
        project, _ = self._run("L1|base=deadpan", first_line={"baseDelivery": "calm"})
        self.assertEqual(project["scenes"][0]["lines"][0]["baseDelivery"], ["deadpan"])

    def test_job_none_clears_the_base_only_under_overwrite_and_keeps_the_rest(self) -> None:
        project, _ = self._run("L1|base=none|rate=1.1", first_line={"baseDelivery": ["calm"]}, overwrite_existing=True)
        line = project["scenes"][0]["lines"][0]
        self.assertNotIn("baseDelivery", line)
        self.assertEqual(line["speechRate"], 1.1)
        project, _ = self._run("L1|base=none", first_line={"baseDelivery": ["calm"]})
        self.assertEqual(project["scenes"][0]["lines"][0]["baseDelivery"], ["calm"])

    def test_an_unusable_base_under_overwrite_gives_way_to_the_line_start_tag_and_the_siblings_apply(self) -> None:
        # 2026-12-11 (owner): the line-start delivery tag is the base; under overwrite it replaces the stored base
        # unless the model wrote a usable base field.
        response = "L1|base=soft breathy giggle|tags=shy@line_start|rate=1.1|direction=静かに"
        project, _ = self._run(response, first_line={"baseDelivery": ["calm"]}, overwrite_existing=True)
        line = project["scenes"][0]["lines"][0]
        self.assertEqual((line["baseDelivery"], line["text"], line["speechRate"]), (["shy"], "おはようございます。", 1.1))
        project, _ = self._run(response, first_line={"baseDelivery": ["calm"]})
        line = project["scenes"][0]["lines"][0]
        self.assertEqual(line["baseDelivery"], ["calm"])  # without overwrite the stored base stays

    def test_base_works_with_the_fields_in_any_order_and_drops_an_unknown_part_only(self) -> None:
        project, _ = self._run("L1|rate=1.1|base=calm, foo, deadpan|tags=NONE")
        self.assertEqual(project["scenes"][0]["lines"][0]["baseDelivery"], ["calm", "deadpan"])

    def test_job_level_tag_item_off_sets_no_base(self) -> None:
        project, _ = self._run("L1|base=calm|rate=1.1", tag_expressions=False)
        self.assertNotIn("baseDelivery", project["scenes"][0]["lines"][0])

    def test_a_cut_last_row_loses_only_its_base(self) -> None:
        raw = "L1|tags=calm@おはよう|rate=1.1|base=cal"
        line = self._run_raw(raw, True)
        self.assertNotIn("baseDelivery", line)
        self.assertEqual((line["text"], line["speechRate"]), ("[calm]おはようございます。今日もよろしくね。", 1.1))
        complete = self._run_raw("L1|rate=1.1|base=calm", False)
        self.assertEqual(complete["baseDelivery"], ["calm"])

    def test_job_without_free_tags_keeps_the_plain_message(self) -> None:
        _, job = self._run("L1|tags=calm@おはよう|rate=1.1\nL2|rate=1.0")
        self.assertEqual(job["message"], "AI演出を反映しました。")

    def test_real_job_prompt_names_no_emoji_and_carries_the_tag_switch(self) -> None:
        _, _, completion = self._run_job("L1|rate=1.0")
        sent = completion.call_args.kwargs
        text = (sent["system"] + json.dumps(sent["user"], ensure_ascii=False)).lower()
        for word in ("emoji", "絵文字", "v5", "generation"):
            self.assertNotIn(word, text)
        self.assertIn('"tags": "許可"', json.dumps(sent["user"], ensure_ascii=False))

    def test_job_level_tag_item_off_inserts_nothing_even_for_a_cast_that_is_on(self) -> None:
        project, _, completion = self._run_job("L1|tags=calm@おはよう|rate=1.1", tag_expressions=False)
        self.assertEqual(project["scenes"][0]["lines"][0]["text"], "おはようございます。")
        self.assertEqual(project["scenes"][0]["lines"][0]["speechRate"], 1.1)
        self.assertNotIn("表情タグ=許可", json.dumps(completion.call_args.kwargs["user"], ensure_ascii=False))

    def _run_raw(self, raw: str, partial: bool) -> dict[str, Any]:
        from server.modules.llm_contracts import LlmContractResult, LlmTransportResult

        result = LlmContractResult((), "legacy", raw, (), LlmTransportResult(content=raw, partial=partial))
        with patch("server.modules.llm_completion_service.complete_records", return_value=result):
            project, _ = self._run(raw, "おはようございます。今日もよろしくね。")
        return project["scenes"][0]["lines"][0]

    def test_cut_last_line_drops_only_the_cut_record(self) -> None:
        raw = "L1|tags=calm@おはよう;<whisper>@おはよ"
        self.assertEqual(self._run_raw(raw, True)["text"], "[calm]おはようございます。今日もよろしくね。")
        self.assertEqual(self._run_raw(raw, False)["text"], "[calm]<whisper>おはよ</whisper>うございます。今日もよろしくね。")

    def test_cut_is_judged_on_the_last_row_whatever_the_field_order(self) -> None:
        for raw in (
            "L1|rate=1.1|gap=0.5|tags=calm@おはよう;<whisper>@よろし",
            "L1|direction=静かに|tags=calm@おはよう;<whisper>@よろし",
        ):
            line = self._run_raw(raw, True)
            self.assertEqual(line["text"], "[calm]おはようございます。今日もよろしくね。")
            self.assertEqual(line.get("speechRate", 1.1), 1.1)
        line = self._run_raw("L1|tags=calm@おはよう|rate=1.1|gap=0.", True)
        self.assertEqual((line["text"], line["speechRate"], "gapSeconds" in line), ("[calm]おはようございます。今日もよろしくね。", 1.1, False))
        # a cut inside the next item's key leaves the complete record alone
        line = self._run_raw("L1|tags=calm@おはよう;<whisper>@よろしくね|ra", True)
        self.assertEqual(line["text"], "[calm]おはようございます。今日も<whisper>よろしくね</whisper>。")

    def test_duplicate_line_ids_merge_per_field_and_only_the_physical_last_row_can_be_cut(self) -> None:
        raw = "L1|tags=calm@おはよう|rate=1.1|gap=0.5\nL1|rate=1.2|direction=静かに|gap=0."
        line = self._run_raw(raw, True)
        self.assertEqual((line["text"], line["speechRate"], line["gapSeconds"]), ("[calm]おはようございます。今日もよろしくね。", 1.2, 0.5))

    def test_cut_at_every_position_never_splits_a_word_and_keeps_siblings(self) -> None:
        full = "L1|rate=1.1|gap=0.5|tags=calm@おはよう;<whisper>@よろしくね|direction=静かに"
        for size in range(1, len(full) + 1):
            line = self._run_raw(full[:size], True)
            text = line["text"]
            if "<whisper>" in text:
                self.assertIn("<whisper>よろしくね</whisper>", text, full[:size])
            if size > full.index("calm@おはよう") + len("calm@おはよう") + 1:
                self.assertTrue(text.startswith("[calm]"), full[:size])
            if size > full.index("|gap") + 1 and "|gap=0.5" in full[:size]:
                self.assertEqual(line["speechRate"], 1.1)


if __name__ == "__main__":
    unittest.main()
