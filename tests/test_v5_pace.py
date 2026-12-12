"""話速 on v5: no duration scale, a whole-line pace scope on a copy of the text (decided 2026-12-12 JST).

The recorded case: the guide line below was generated on v5 at the default 話速 1.2 with no tags; SCENA sent
duration_scale 1/1.2 = 0.8333 (the v4.1 mapping), v5 filled exactly that shorter budget and the end of the line
was cut. Measurements: docs/notes/inference-findings.md ("v5 話速 and length").
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import copy
import unittest
from unittest.mock import patch

from server.app import app  # noqa: F401  (registers the backend dependencies)
from server.modules import draft_packet_budget, inference
from server.modules.export_estimates import draft_playback_seconds, estimated_line_seconds
from server.modules.line_synthesis_inputs import line_speech_timing
from server.modules.v5_pace import rate_band_prompt, whole_line_pace_scope, with_pace_scope
from server.registry import deps
from test_v5_line_generation import V5, V41, generate_line

# The recorded take (guide project, take_e1173072b8d1): renderedText, settings.speechRate 1.2, no target length.
RECORDED_TEXT = "まあ、そうたさんの「とんでもない」は大抵賑やかなだけだけどね。で、そのアプリって何？"


def build(capabilities, text="本文", **settings):
    return inference.synthesis_request(
        text=text, caption=None, output="out.wav", seed=7, ref_wav="ref.wav", quality="fast",
        generation_settings=settings, num_candidates=1, lora_adapter=None, capabilities=capabilities,
    )


class RecordedGuideLineTests(unittest.TestCase):
    def test_default_rate_no_longer_shrinks_the_v5_budget(self) -> None:
        request = generate_line(V5, {"text": RECORDED_TEXT, "speechRate": 1.2})
        self.assertEqual(request["durationScale"], 1.0)
        self.assertIsNone(request["seconds"])
        self.assertEqual(request["text"], RECORDED_TEXT)  # 1.2 is inside the untagged band

    def test_v41_keeps_one_over_rate(self) -> None:
        request = generate_line(V41, {"text": RECORDED_TEXT, "speechRate": 1.2})
        self.assertEqual(request["durationScale"], 0.8333)
        self.assertEqual(request["text"], RECORDED_TEXT)


class RateMappingTests(unittest.TestCase):
    def test_thresholds(self) -> None:
        cases = {0.5: "<slow>本文</slow>", 0.89: "<slow>本文</slow>", 0.9: "本文", 1.2: "本文", 1.3: "本文",
                 1.31: "<fast>本文</fast>", 2.0: "<fast>本文</fast>"}
        for rate, text in cases.items():
            with self.subTest(rate=rate):
                request = build(V5, speechRate=rate)
                self.assertEqual((request["text"], request["durationScale"]), (text, 1.0))

    def test_v41_request_has_no_pace_tags_and_scales_by_rate(self) -> None:
        # v4.1 sends 話速 inside its measured range 0.70-1.35 (speech_rate_range.py): 1.5 goes as 1.35, 0.5 as 0.7.
        for rate, scale in ((0.8, 1.25), (1.5, 0.7407), (0.5, 1.4286)):
            request = build(V41, speechRate=rate)
            self.assertEqual((request["text"], request["durationScale"]), ("本文", scale))

    def test_explicit_seconds_send_no_pace_scope(self) -> None:
        request = build(V5, speechRate=1.6, targetDurationSeconds=3.0)
        self.assertEqual((request["text"], request["seconds"], request["durationScale"]), ("本文", 3.0, 1.0))


class AuthorTagsWinTests(unittest.TestCase):
    def test_author_whole_line_pace_scope_is_kept_as_written(self) -> None:
        for text in ("<slow>本文です。</slow>", "<fast>本文です</fast>。", "[sigh]<slow>本文</slow>", "<fast>本文"):
            for rate in (0.6, 1.8):
                with self.subTest(text=text, rate=rate):
                    self.assertEqual(with_pace_scope(text, rate), text)

    def test_same_scope_in_the_body_is_not_nested(self) -> None:
        self.assertEqual(with_pace_scope("ここは<fast>早口で</fast>言う", 1.6), "ここは<fast>早口で</fast>言う")
        self.assertEqual(with_pace_scope("ここは<slow>ゆっくり</slow>言う", 0.7), "ここは<slow>ゆっくり</slow>言う")

    def test_other_scope_on_a_phrase_combines(self) -> None:
        self.assertEqual(with_pace_scope("ここは<fast>早口で</fast>言う", 0.7),
                         "<slow>ここは<fast>早口で</fast>言う</slow>")
        self.assertEqual(with_pace_scope("<whisper>内緒</whisper>だよ", 1.5), "<fast><whisper>内緒</whisper>だよ</fast>")

    def test_markup_only_text_gets_no_scope(self) -> None:
        self.assertIsNone(whole_line_pace_scope("[sigh]", 1.6))
        self.assertIsNone(whole_line_pace_scope("", 0.6))


class RateBandPromptTests(unittest.TestCase):
    def test_examples_stay_inside_the_requested_range(self) -> None:
        self.assertIn("0.80や1.40のように", rate_band_prompt(0.5, 2.0))
        self.assertIn("0.85や1.35のように", rate_band_prompt(0.85, 1.35))
        self.assertIn("1.40のように", rate_band_prompt(1.0, 1.5))
        self.assertTrue(rate_band_prompt(0.95, 1.25).endswith("rateは1.00にする。"))

    def test_shared_tags_rules_carry_the_bands_and_v41_rules_do_not(self) -> None:
        tags = deps.performance_direction_policy(deps.DraftRequest(
            character_ids=["a", "b"], target_minutes=5, theme="再会", expression_control="tags"))
        emoji = deps.performance_direction_policy(deps.DraftRequest(character_ids=["a", "b"], target_minutes=5, theme="再会"))
        self.assertIn("rateは段階で効く", deps.performance_direction_prompt_rules(tags))
        self.assertNotIn("段階で効く", deps.performance_direction_prompt_rules(emoji))


class LineGenerationTests(unittest.TestCase):
    def test_stored_text_is_unchanged_and_the_take_records_the_scope(self) -> None:
        # v5 reads the stored 話速 (0.5-2.0); the 0.85-1.35 clamp is v4.1's.
        extra = {"text": "[shy]こんにちは", "speechRate": 1.5}
        original = copy.deepcopy(extra)
        request, take = generate_line(V5, extra, with_take=True)
        self.assertEqual(request["text"], "<fast>[shy]こんにちは</fast>")
        self.assertEqual(extra, original)
        self.assertEqual(take["renderedText"], "[shy]こんにちは")
        self.assertEqual((take["paceScope"], take["settings"]["speechRate"]), ("fast", 1.5))

    def test_base_delivery_stays_inside_the_sent_copy_only(self) -> None:
        request, take = generate_line(V5, {"text": "こんにちは", "speechRate": 0.7, "baseDelivery": ["calm"]}, with_take=True)
        self.assertEqual(request["text"], "<slow>[calm]こんにちは</slow>")
        self.assertEqual((take["renderedText"], take["paceScope"]), ("こんにちは", "slow"))

    def test_explicit_target_duration_is_honoured_and_recorded(self) -> None:
        request, take = generate_line(V5, {"speechRate": 1.6, "targetDurationSeconds": 4.0}, with_take=True)
        self.assertEqual((request["seconds"], request["text"]), (4.0, "[shy]こんにちは"))
        self.assertEqual(take["targetDurationSeconds"], 4.0)
        self.assertNotIn("paceScope", take)

    def test_v5_uses_the_unclamped_stored_rate_and_v41_keeps_its_clamp(self) -> None:
        for rate, scope in ((1.32, "fast"), (2.0, "fast"), (0.89, "slow"), (0.5, "slow"), (1.0, None)):
            with self.subTest(rate=rate):
                request, take = generate_line(V5, {"text": "こんにちは", "speechRate": rate}, with_take=True)
                self.assertEqual((take["settings"]["speechRate"], take.get("paceScope")), (rate, scope))
                self.assertEqual(request["durationScale"], 1.0)
        project_default = generate_line(V5, {"text": "こんにちは"}, with_take=True, project_settings={"speechRate": 1.8})[1]
        self.assertEqual((project_default["settings"]["speechRate"], project_default["paceScope"]), (1.8, "fast"))
        request, take = generate_line(V41, {"speechRate": 2.0}, with_take=True)
        self.assertEqual((take["settings"]["speechRate"], request["durationScale"]), (1.35, 0.7407))
        self.assertEqual(generate_line(V41, {"speechRate": 0.5})["durationScale"], 1.4286)

    def test_v41_take_has_no_v5_metadata(self) -> None:
        _, take = generate_line(V41, {"speechRate": 1.6}, with_take=True)
        self.assertNotIn("paceScope", take)
        self.assertNotIn("tailDiagnostic", take)


def cue_project(model_capabilities_target: str = "") -> tuple[dict, dict]:
    basis = {"id": "a", "characterId": "one", "text": "一", "cueId": "cue", "selectedTakeId": "take-a",
             "takes": [{"id": "take-a", "durationSeconds": 4.0, "createdAt": 1, "settings": {"speechRate": 1.0}}]}
    target = {"id": "b", "characterId": "two", "text": "二", "cueId": "cue"}
    return {"settings": {"speechRate": 1.2}, "scenes": [{"lines": [basis, target]}]}, target


class LinkedCueTests(unittest.TestCase):
    def timing(self, capabilities, *, selection=None, **line_extra):
        project, target = cue_project()
        target.update(line_extra)
        with (patch("server.modules.tts_registry.selected_model_capabilities", return_value=capabilities),
              patch("server.modules.tts_registry.model_capabilities_for_selection", return_value=selection or capabilities)):
            return line_speech_timing(project, target)

    def test_the_running_model_decides_not_the_project_selection(self) -> None:
        # One v5 decision for timing, the request and the take metadata: the model the worker runs.
        self.assertEqual(self.timing(V5, selection=V41), (1.2, None))
        self.assertEqual(self.timing(V41, selection=V5), (1.2, 3.3))

    def test_v41_cue_member_follows_the_other_take(self) -> None:
        self.assertEqual(self.timing(V41), (1.2, 3.3))

    def test_v5_cue_member_keeps_its_predicted_length(self) -> None:
        self.assertEqual(self.timing(V5), (1.2, None))
        self.assertEqual(self.timing(V5, speechRate=1.9), (1.9, None))

    def test_v5_explicit_target_is_still_sent(self) -> None:
        self.assertEqual(self.timing(V5, targetDurationSeconds=2.5), (1.2, 2.5))

    def test_restored_take_reuses_its_recorded_target(self) -> None:
        project, target = cue_project()
        restore = {"settings": {"speechRate": 1.0}, "targetDurationSeconds": 3.3}
        with patch("server.modules.tts_registry.selected_model_capabilities", return_value=V5):
            self.assertEqual(line_speech_timing(project, target, restore), (1.0, 3.3))


class EstimateTests(unittest.TestCase):
    def test_v41_estimate_is_unchanged(self) -> None:
        self.assertAlmostEqual(estimated_line_seconds("あ" * 55, 1.0), 10.0)
        self.assertAlmostEqual(estimated_line_seconds("あ" * 66, 1.2), 10.0)

    def test_v5_estimate_follows_the_pace_scope_not_one_over_rate(self) -> None:
        text = "あ" * 50
        self.assertAlmostEqual(estimated_line_seconds(text, 1.2, v5=True), 10.0)
        self.assertAlmostEqual(estimated_line_seconds(text, 1.0, v5=True), 10.0)
        self.assertAlmostEqual(estimated_line_seconds(text, 1.5, v5=True), 7.45)
        self.assertAlmostEqual(estimated_line_seconds(text, 0.8, v5=True), 13.8)

    def test_v5_estimate_skips_markup_and_reads_the_authors_whole_line_scope(self) -> None:
        self.assertAlmostEqual(estimated_line_seconds("[sigh]" + "あ" * 50 + "[laugh]", 1.2, v5=True), 10.0)
        self.assertAlmostEqual(estimated_line_seconds("<slow>" + "あ" * 50 + "</slow>", 1.6, v5=True), 13.8)

    def test_draft_playback_reads_v5_lines_as_v5(self) -> None:
        # 1.6 is clamped to 1.35 on v4.1 only; on v5 1.6 sends <fast> and a project default of 0.6 sends <slow>.
        scenes = [{"lines": [{"text": "あ" * 50}, {"text": "い" * 50, "speechRate": 1.6}]}]
        settings = {"speechRate": 1.2, "lineGap": 0.0}
        self.assertAlmostEqual(draft_playback_seconds(scenes, settings), 50 / 6.6 + 50 / 7.425, delta=0.06)
        self.assertAlmostEqual(draft_playback_seconds(scenes, settings, v5=True), 10.0 + 7.45, delta=0.06)
        slow_default = [{"lines": [{"text": "あ" * 50}]}]
        self.assertAlmostEqual(draft_playback_seconds(slow_default, {"speechRate": 0.6, "lineGap": 0.0}, v5=True), 13.8)
        self.assertAlmostEqual(draft_playback_seconds(slow_default, {"speechRate": 0.6, "lineGap": 0.0}),
                               50 / (5.5 * 0.7), delta=0.06)

    def test_draft_character_target_uses_the_same_reading(self) -> None:
        emoji = deps.DraftRequest(character_ids=["a", "b"], target_minutes=5, theme="再会")
        tags = deps.DraftRequest(character_ids=["a", "b"], target_minutes=5, theme="再会", expression_control="tags")
        self.assertEqual(draft_packet_budget.duration_character_target(emoji), 1520)
        self.assertEqual(draft_packet_budget.duration_character_target(tags), 1392)


if __name__ == "__main__":
    unittest.main()
