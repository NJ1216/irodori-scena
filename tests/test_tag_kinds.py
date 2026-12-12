"""The three v5 tag kinds (表情, 音, 範囲): switches, prompt blocks, acceptance and removal."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from typing import Any

from direction_fixtures import direction_row
from server.app import AiDirectionRequest, AiJobRequest, DraftCastSettings, DraftRequest
from server.modules.ai_direction import _apply_removals, _performance_patch
from server.modules.ai_direction_prompt import build_direction_prompt
from server.modules.ai_direction_tags import tag_cast_context, tag_row_flags
from server.modules.direction_fields import apply_performance_direction, performance_direction_policy
from server.modules.direction_tags import directed_tag_text
from server.modules.llm_expression_mode import cast_expression_preference, enabled_tag_kinds
from server.modules.llm_expression_prompts import (
    dialogue_output_record, dialogue_schema_example, draft_tag_guidance, tag_field_rules, tag_performance_rulebook,
)
from server.modules.llm_tag_policy import TagReport
from server.modules.tag_kinds import ALL_TAG_GROUPS, markup_groups, strip_markup_groups
import test_ai_direction_v5

EXPRESSION, SOUND, SCOPE = frozenset({"expression"}), frozenset({"sound"}), frozenset({"scope"})
TEXT = "おはようございます。今日もよろしくね。"
ALL_RECORDS = "calm@line_start;soft exhale@line_end;<whisper>@よろしくね;rainy mood@おはよう~雨の朝の気配"


def _direction(**overrides: Any) -> AiDirectionRequest:
    fields: dict[str, Any] = {
        "line_ids": ["l"], "expression_control": "tags", "emoji_expressions": False,
        "cast_settings": {"a": {"tag_expressions": True}, "b": {"tag_expressions": False}},
    }
    fields.update(overrides)
    return AiDirectionRequest(**fields)


def _draft(**overrides: Any) -> DraftRequest:
    fields: dict[str, Any] = {
        "character_ids": ["a", "b"], "target_minutes": 1, "theme": "t", "expression_control": "tags",
        "cast_settings": {
            "a": DraftCastSettings(tag_expressions=True),
            "b": DraftCastSettings(sound_tags=True, scope_tags=True),
        },
    }
    fields.update(overrides)
    return DraftRequest(**fields)


def _row(cast: str = "a", text: str = TEXT, **flags: bool) -> dict[str, Any]:
    return direction_row(id="l", character_id=cast, text=text, **flags)


class KindSwitchTests(unittest.TestCase):
    def test_defaults_are_expression_only_for_old_clients(self) -> None:
        self.assertEqual(DraftCastSettings().sound_tags, False)
        self.assertEqual(DraftCastSettings().scope_tags, False)
        request = _draft(cast_settings={}, tag_expressions=True)
        self.assertEqual(enabled_tag_kinds(request, "a"), EXPRESSION)

    def test_draft_kinds_are_per_cast_with_request_level_fallback(self) -> None:
        request = _draft(sound_tags=True)
        self.assertEqual(enabled_tag_kinds(request, "a"), EXPRESSION)
        self.assertEqual(enabled_tag_kinds(request, "b"), SOUND | SCOPE)
        self.assertEqual(enabled_tag_kinds(request, "c"), SOUND)  # no setting of its own: the request-level kinds
        self.assertEqual(enabled_tag_kinds(request.model_copy(update={"expression_control": "emoji"}), "a"), frozenset())

    def test_direction_kinds_are_the_job_kinds_behind_each_casts_switch(self) -> None:
        request = _direction(tag_expressions=True, sound_tags=True)
        self.assertEqual(enabled_tag_kinds(request, "a"), EXPRESSION | SOUND)
        self.assertEqual(enabled_tag_kinds(request, "b"), frozenset())  # the cast switch gates every kind
        self.assertEqual(enabled_tag_kinds(request, "other"), EXPRESSION | SOUND)  # no cast setting: the job kinds
        self.assertEqual(enabled_tag_kinds(_direction(scope_tags=True), "a"), SCOPE)
        self.assertEqual(enabled_tag_kinds(_direction(), "a"), frozenset())

    def test_a_request_without_kind_switches_keeps_one_switch_for_every_kind(self) -> None:
        from types import SimpleNamespace

        legacy = SimpleNamespace(expression_control="tags", tag_expressions=True, cast_settings={})
        self.assertEqual(enabled_tag_kinds(legacy, "a"), ALL_TAG_GROUPS)

    def test_cast_preference_lists_the_allowed_kinds(self) -> None:
        request = _draft()
        self.assertEqual(cast_expression_preference(request, "a", None), {"tags": "許可", "tag_kinds": "表情"})
        self.assertEqual(cast_expression_preference(request, "b", None), {"tags": "許可", "tag_kinds": "音・範囲"})
        none = _draft(cast_settings={"a": DraftCastSettings()})
        self.assertEqual(cast_expression_preference(none, "a", None), {"tags": "禁止"})

    def test_direction_cast_context_and_row_flags_follow_the_kinds(self) -> None:
        request = _direction(tag_expressions=True, scope_tags=True)
        context = tag_cast_context(request, [{"cast": "A", "preferences": {"emoji": "許可", "fillers": "x"}},
                                             {"cast": "B", "preferences": {"emoji": "許可"}}], {"a": "A", "b": "B"})
        self.assertEqual(context[0]["preferences"], {"tags": "許可", "tag_kinds": "表情・範囲", "fillers": "x"})
        self.assertEqual(context[1]["preferences"], {"tags": "禁止"})
        self.assertEqual(tag_row_flags(request, "a"), {"tag_allowed": True, "sound_allowed": False, "scope_allowed": True})

    def test_models_validate_the_new_switches(self) -> None:
        self.assertTrue(_direction(sound_tags=True, speech_rate=False, gap_seconds=False, stage_direction=False).sound_tags)
        self.assertTrue(_direction(remove_scope_tags=True, speech_rate=False, gap_seconds=False, stage_direction=False))
        with self.assertRaises(ValueError):
            _direction(sound_tags=True, remove_sound_tags=True)
        with self.assertRaises(ValueError):
            _direction(scope_tags=True, remove_scope_tags=True)
        job = AiJobRequest(mode="direction", line_ids=["l"], direction_speech_rate=True, sound_tags=True, remove_scope_tags=True)
        direction = job.direction_request()
        self.assertEqual((direction.sound_tags, direction.remove_scope_tags), (True, True))
        self.assertTrue(AiJobRequest(mode="draft", character_ids=["a"], theme="t", scope_tags=True).draft_request().scope_tags)


class RulebookTests(unittest.TestCase):
    MARKERS = {"expression": ("話し方タグは", "自由タグは", "calm, deadpan@line_start"), "sound": ("音タグは",), "scope": ("範囲タグは", "<slow>", "打ち明け話・内緒話の部分は<whisper>", "範囲タグを複数付けてよい")}

    def test_each_kind_alone_carries_only_its_own_blocks(self) -> None:
        for kind, own in self.MARKERS.items():
            text = tag_performance_rulebook(frozenset({kind}))
            for marker in own:
                self.assertIn(marker, text, (kind, marker))
            for other, markers in self.MARKERS.items():
                if other != kind:
                    for marker in markers:
                        self.assertNotIn(marker, text, (kind, marker))

    def test_all_kinds_keep_the_established_numbering_and_a_subset_is_renumbered(self) -> None:
        text = tag_performance_rulebook()
        self.assertTrue(text.startswith("【SCENA 表情タグ演出ルール】\n1. "))
        self.assertEqual([line[:2] for line in text.splitlines()[1:]], [f"{n}." for n in range(1, 9)])
        self.assertEqual(tag_performance_rulebook(frozenset({"sound", "scope"})).count("\n"), 5)

    def _prompt(self, request: AiDirectionRequest, casts: tuple[str, ...] = ("a",)) -> tuple[str, str]:
        rows = [{**_row(cast), **tag_row_flags(request, cast)} for cast in casts]
        system, user = build_direction_prompt(request, rows, [], [], [])
        return system, json.dumps(user, ensure_ascii=False)

    def test_direction_prompt_carries_only_the_enabled_kinds(self) -> None:
        system, user = self._prompt(_direction(sound_tags=True))
        self.assertIn("音タグは", system)
        for gone in ("話し方タグは", "自由タグは", "base=", "範囲タグは", "tags, base"):
            self.assertNotIn(gone, system)
        self.assertIn("使う項目はtags, rate, gap, directionだけ", system)
        self.assertIn("音タグ=許可", user)
        self.assertNotIn("表情タグ=", user)
        self.assertIn("音タグの挿入", user)
        scope_system, _ = self._prompt(_direction(scope_tags=True))
        self.assertIn("範囲タグは", scope_system)
        self.assertNotIn("音タグは", scope_system)
        all_system, all_user = self._prompt(_direction(tag_expressions=True, sound_tags=True, scope_tags=True))
        for marker in ("話し方タグは", "音タグは", "範囲タグは", "自由タグは", "別の欄にはしない"):
            self.assertIn(marker, all_system)
        self.assertIn("表情タグ=許可|音タグ=許可|範囲タグ=許可", all_user)

    def test_direction_prompt_with_no_kind_has_no_tag_rules(self) -> None:
        system, _ = self._prompt(_direction())
        for gone in ("話し方タグは", "音タグは", "範囲タグは", "別の欄にはしない"):
            self.assertNotIn(gone, system)

    def test_draft_guidance_and_field_rules_follow_the_casts(self) -> None:
        self.assertIn("preferences.tag_kinds", draft_tag_guidance(True))
        self.assertNotIn("tag_kinds", draft_tag_guidance())
        rules = tag_field_rules(performance_direction_policy(_draft()))
        for marker in ("話し方タグは", "音タグは", "範囲タグは", "preferences.tag_kinds"):
            self.assertIn(marker, rules)
        only_sound = tag_field_rules(performance_direction_policy(_draft(cast_settings={"a": DraftCastSettings(sound_tags=True)})))
        self.assertIn("音タグは", only_sound)
        for gone in ("話し方タグは", "自由タグは", "@line_start`で書く"):
            self.assertNotIn(gone, only_sound)
        uniform = tag_field_rules(performance_direction_policy(_draft(cast_settings={
            "a": DraftCastSettings(tag_expressions=True, sound_tags=True, scope_tags=True)})))
        self.assertIn("表情タグ=許可の行だけ", uniform)

    def test_dialogue_pieces_omit_base_and_use_a_sample_of_the_enabled_kind(self) -> None:
        # 2026-12-11: no base field and no placeholder; the sample tag follows the first enabled kind.
        self.assertIn("tags=calm@line_start", dialogue_output_record(False, True))
        self.assertNotIn("base", dialogue_output_record(False, True))
        self.assertIn("@line_end", dialogue_output_record(False, True, SOUND))
        sound = dialogue_schema_example(True, {"A": True}, set(), SOUND)["developments"][0]["lines"][0]["tags"]
        scope = dialogue_schema_example(True, {"A": True}, set(), SCOPE)["developments"][0]["lines"][0]["tags"]
        self.assertTrue(sound.endswith("@line_end") and not sound.startswith("<"))
        self.assertTrue(scope.startswith("<"))


class AcceptanceTests(unittest.TestCase):
    def test_disabled_kinds_are_dropped_and_their_siblings_kept(self) -> None:
        for kinds, expected in (
            (EXPRESSION, "[calm][rainy mood]おはようございます。今日もよろしくね。"),
            (SOUND, "おはようございます。今日もよろしくね。[soft exhale]"),
            (SCOPE, "おはようございます。今日も<whisper>よろしくね</whisper>。"),
            (EXPRESSION | SOUND, "[calm][rainy mood]おはようございます。今日もよろしくね。[soft exhale]"),
            (ALL_TAG_GROUPS, "[calm][rainy mood]おはようございます。今日も<whisper>よろしくね</whisper>。[soft exhale]"),
        ):
            report = TagReport()
            directed = directed_tag_text(TEXT, ALL_RECORDS, overwrite=False, complete=True, report=report, kinds=kinds)
            self.assertEqual(directed, expected, kinds)
            self.assertEqual(report.proposed, 4)
            disabled = [code for _raw, code in report.dropped if code == "kind_disabled"]
            self.assertEqual(len(disabled), 4 - report.accepted, kinds)
        self.assertIsNone(directed_tag_text(TEXT, ALL_RECORDS, overwrite=False, complete=True, kinds=frozenset()))

    def test_a_truncated_record_and_a_disabled_one_are_both_dropped_alone(self) -> None:
        report = TagReport()
        directed = directed_tag_text(TEXT, "calm@line_start;soft exhale@line_end;<whisper>@よろし", overwrite=False,
                                     complete=False, report=report, kinds=EXPRESSION)
        self.assertEqual(directed, "[calm]" + TEXT)
        self.assertEqual(sorted(code for _raw, code in report.dropped), ["kind_disabled", "truncated"])

    def test_existing_tags_of_other_kinds_neither_block_nor_get_replaced(self) -> None:
        source = "[calm]おはよう<whisper>ございます</whisper>。"
        self.assertIsNone(directed_tag_text(source, "shy@line_start", overwrite=False, complete=True, kinds=EXPRESSION))
        self.assertIsNone(directed_tag_text(source, "<soft>@おはよう", overwrite=False, complete=True, kinds=SCOPE))
        self.assertIsNone(directed_tag_text(source, "shy@line_start", overwrite=False, complete=True, kinds=SOUND | SCOPE))
        replaced = directed_tag_text(source, "shy@line_start", overwrite=True, complete=True, kinds=EXPRESSION)
        self.assertEqual(replaced, "[shy]おはよう<whisper>ございます</whisper>。")
        sound = directed_tag_text(source, "soft exhale@line_end", overwrite=True, complete=True, kinds=SOUND)
        self.assertEqual(sound, "[calm]おはよう<whisper>ございます</whisper>。[soft exhale]")

    def test_without_overwrite_an_existing_tag_blocks_only_its_own_kind(self) -> None:
        source = "[calm]おはよう。"
        report = TagReport()
        directed = directed_tag_text(source, "shy@line_start;soft exhale@line_end;<whisper>@おはよう", overwrite=False,
                                     complete=True, report=report, kinds=ALL_TAG_GROUPS)
        self.assertEqual(directed, "[calm]<whisper>おはよう</whisper>。[soft exhale]")
        self.assertEqual(report.dropped, [("shy@line_start", "existing_kind")])
        self.assertEqual(directed_tag_text("おはよう[soft exhale]。", "pause@line_end;calm@line_start", overwrite=False,
                                           complete=True, kinds=ALL_TAG_GROUPS), "[calm]おはよう[soft exhale]。")

    def test_the_direction_prompt_says_the_same_kind_is_not_proposed_again(self) -> None:
        request = _direction(sound_tags=True)
        _, user = build_direction_prompt(request, [{**_row("a"), **tag_row_flags(request, "a")}], [], [], [])
        self.assertIn("ある種類のタグが既にある行には、その種類のタグを提案しない", json.dumps(user, ensure_ascii=False))

    def test_direction_patch_applies_the_job_kinds_for_the_casts_that_are_on(self) -> None:
        request = _direction(tag_expressions=True, sound_tags=True)
        report = TagReport()
        values = {"tags": ALL_RECORDS, "base": "calm", "rate": "1.1"}
        patch = _performance_patch(request, _row("a"), values, set(), tag_report=report)
        # The leading [calm] equals the base delivery and is redundant on v5 (owner decision 2026-12-11).
        self.assertEqual(patch["text"], "[rainy mood]おはようございます。今日もよろしくね。[soft exhale]")
        self.assertEqual((patch["baseDelivery"], patch["speechRate"]), (["calm"], 1.1))
        self.assertEqual([code for _raw, code in report.dropped], ["kind_disabled"])
        off = _performance_patch(request, _row("b"), values, set())
        self.assertEqual(set(off), {"speechRate"})

    def test_the_base_proposal_needs_the_expression_kind(self) -> None:
        report = TagReport()
        patch = _performance_patch(_direction(sound_tags=True), _row("a"), {"base": "calm", "tags": "soft exhale@line_end"},
                                   set(), tag_report=report)
        self.assertNotIn("baseDelivery", patch)
        self.assertEqual(patch["text"], TEXT + "[soft exhale]")
        self.assertIn(("calm", "kind_disabled"), report.dropped)

    def test_a_draft_mixes_kinds_per_cast(self) -> None:
        policy = performance_direction_policy(_draft())
        values = {"tags": ALL_RECORDS, "base": "calm"}
        patch_a = apply_performance_direction(policy, _row("a"), values, character_id="a")
        patch_b = apply_performance_direction(policy, _row("b"), values, character_id="b")
        # The leading [calm] equals the base delivery and is redundant on v5 (owner decision 2026-12-11).
        self.assertEqual(patch_a["text"], "[rainy mood]おはようございます。今日もよろしくね。")
        self.assertEqual(patch_a["baseDelivery"], ["calm"])
        self.assertEqual(patch_b["text"], "おはようございます。今日も<whisper>よろしくね</whisper>。[soft exhale]")
        self.assertNotIn("baseDelivery", patch_b)

    def test_the_draft_performance_pass_keeps_each_casts_kinds(self) -> None:
        from server.modules.draft_performance import _direction_request

        direction = _direction_request(_draft())
        self.assertEqual(enabled_tag_kinds(direction, "a"), EXPRESSION)
        self.assertEqual(enabled_tag_kinds(direction, "b"), SOUND | SCOPE)
        self.assertEqual(direction.tag_expressions, False)  # no job-level tag item for a draft

    def test_a_real_direction_job_sends_and_accepts_only_the_enabled_kinds(self) -> None:
        runner = test_ai_direction_v5.TagDirectionJobTests("test_job_applies_tags_and_counts_free_tags")
        project, job, completion = runner._run_job(
            "L1|tags=calm@line_start;soft exhale@line_end;<whisper>@おはよう|rate=1.1",
            tag_expressions=False, sound_tags=True, scope_tags=False,
        )
        sent = completion.call_args.kwargs
        self.assertIn("音タグは", sent["system"])
        self.assertNotIn("話し方タグは", sent["system"])
        self.assertIn('"tag_kinds": "音"', json.dumps(sent["user"], ensure_ascii=False))
        line = project["scenes"][0]["lines"][0]
        self.assertEqual((line["text"], line["speechRate"], job["status"]), ("おはようございます。[soft exhale]", 1.1, "completed"))


class RemovalTests(unittest.TestCase):
    TEXT = "[calm]<whisper>おはよう</whisper>[soft exhale]ございます。[rainy mood]😊"

    def _removed(self, **flags: bool) -> str:
        line = {"text": self.TEXT}
        request = _direction(speech_rate=False, gap_seconds=False, stage_direction=False, **flags)
        self.assertEqual(_apply_removals(line, request), line["text"] != self.TEXT)
        return line["text"]

    def test_expression_removal_takes_delivery_and_free_tags_only(self) -> None:
        self.assertEqual(self._removed(remove_tag_expressions=True), "<whisper>おはよう</whisper>[soft exhale]ございます。😊")

    def test_sound_removal_takes_sound_tags_only(self) -> None:
        self.assertEqual(self._removed(remove_sound_tags=True), "[calm]<whisper>おはよう</whisper>ございます。[rainy mood]😊")

    def test_scope_removal_unwraps_the_markers_and_keeps_the_words(self) -> None:
        self.assertEqual(self._removed(remove_scope_tags=True), "[calm]おはよう[soft exhale]ございます。[rainy mood]😊")

    def test_every_kind_together_and_a_removal_beside_an_addition(self) -> None:
        self.assertEqual(self._removed(remove_tag_expressions=True, remove_sound_tags=True, remove_scope_tags=True),
                         "おはよう" + "ございます。😊")
        self.assertEqual(self._removed(remove_sound_tags=True, tag_expressions=True),
                         "[calm]<whisper>おはよう</whisper>ございます。[rainy mood]😊")

    def test_markup_helpers_classify_by_kind(self) -> None:
        self.assertEqual(markup_groups(self.TEXT), {"expression", "sound", "scope"})
        self.assertEqual(markup_groups("[calm, deadpan]x"), {"expression"})
        self.assertEqual(markup_groups("plain"), set())
        self.assertEqual(strip_markup_groups(self.TEXT, ["sound"]).count("["), 2)

    def test_a_job_with_only_removals_never_asks_the_llm(self) -> None:
        from server.modules.ai_direction import _requires_llm

        request = _direction(remove_sound_tags=True, speech_rate=False, gap_seconds=False, stage_direction=False)
        self.assertFalse(_requires_llm(request))
        self.assertTrue(_requires_llm(_direction(scope_tags=True, speech_rate=False, gap_seconds=False, stage_direction=False)))


if __name__ == "__main__":
    unittest.main()
