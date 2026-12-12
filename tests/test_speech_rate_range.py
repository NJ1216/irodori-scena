"""話速 range per engine (owner decision 2026-12-12 JST): v4.1 0.70-1.35 everywhere, v5 0.5-2.0.

Before, the UI accepted 0.5-2.0 on v4.1 while generation silently clamped to 0.85-1.35. Measurements:
docs/notes/inference-findings.md ("v4.1 話速 safe range"); rules: v5 support design, section 9.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import copy
import unittest
from unittest.mock import patch

from server.app import app  # noqa: F401  (registers the backend dependencies)
from server.modules import inference
from server.modules.direction_fields import (
    apply_performance_direction,
    parse_direction_values,
    performance_direction_policy,
    performance_direction_prompt_rules,
)
from server.modules.export_estimates import estimated_draft_seconds
from server.modules.line_synthesis_inputs import line_speech_timing
from server.modules.llm_expression_mode import with_expression_control
from server.modules.script_assistant_jobs import _direct_rows
from server.modules.script_assistant_models import ScriptAssistantRequest
from server.modules.speech_rate_range import clamp_speech_rate, fit_speech_rate_range, request_speech_rate
from server.modules.tts_catalog import capability_fields, tts_catalog
from server.modules.voice_design import CandidateRequest
from server.modules.voice_design_inputs import candidate_inputs
from server.registry import deps
from test_v5_line_generation import V5, V41

CAPS = "server.modules.tts_registry.selected_model_capabilities"
BASE = {"base_url": "http://127.0.0.1:9999/v1", "model": "test-model"}
# Recorded draft output (ai_job_a26cfe9b543e, dialogue-01): a malformed rate next to usable sibling fields.
RECORDED_MALFORMED_RATE = "tags=gentle, affectionate@line_start|rate=0 willing to 1.00|gap=0.80|direction=穏やかに"


def _fitted(request, capabilities):
    with patch(CAPS, return_value=capabilities):
        return with_expression_control(request)


def _draft(**overrides):
    return deps.DraftRequest(**BASE, character_ids=["cast-a"], target_minutes=1, theme="雨の朝の挨拶。",
                             cast_settings={"cast-a": {"emoji_expressions": False}}, **overrides)


class EngineRangeTests(unittest.TestCase):
    def test_capabilities_publish_the_range_per_generation(self) -> None:
        self.assertEqual(capability_fields("v4.1", True)["speechRateRange"], {"min": 0.7, "max": 1.35})
        self.assertEqual(capability_fields("v5", True)["speechRateRange"], {"min": 0.5, "max": 2.0})
        for item in tts_catalog()["models"]:
            expected = {"min": 0.5, "max": 2.0} if item["generation"] == "v5" else {"min": 0.7, "max": 1.35}
            self.assertEqual(item["speechRateRange"], expected, item["id"])

    def test_clamp_keeps_the_value_inside_the_engine_range(self) -> None:
        cases = ((0.5, 0.7), (2.0, 1.35), (1.0, 1.0), ("x", 1.2), (float("nan"), 1.2), (True, 1.2), (None, 1.2))
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(clamp_speech_rate(value, 1.2, v5=False), expected)
        self.assertEqual(clamp_speech_rate(0.5, 1.2, v5=True), 0.5)
        self.assertEqual(clamp_speech_rate(2.5, 1.2, v5=True), 2.0)
        self.assertEqual(fit_speech_rate_range(1.5, 2.0, v5=False), (1.35, 1.35))


class AiRequestRangeTests(unittest.TestCase):
    def test_draft_range_is_fitted_on_v41_only_and_the_project_rate_is_kept(self) -> None:
        request = _draft(performance_speech_rate_min=0.5, performance_speech_rate_max=2.0, speech_rate=1.8)
        v41 = _fitted(request, V41)
        self.assertEqual((v41.performance_speech_rate_min, v41.performance_speech_rate_max, v41.speech_rate), (0.7, 1.35, 1.8))
        self.assertEqual(request_speech_rate(v41), 1.35)  # prompts and estimates read it clamped
        v5 = _fitted(request, V5)
        self.assertEqual((v5.performance_speech_rate_min, v5.performance_speech_rate_max, v5.speech_rate), (0.5, 2.0, 1.8))
        self.assertEqual((request.performance_speech_rate_min, request.speech_rate), (0.5, 1.8))  # the original is a copy

    def test_default_ai_range_is_the_v41_range(self) -> None:
        request = _draft()
        self.assertEqual((request.performance_speech_rate_min, request.performance_speech_rate_max), (0.7, 1.35))

    def test_direction_switch_is_not_a_rate(self) -> None:
        request = deps.AiDirectionRequest(line_ids=["line-a"], speech_rate_min=0.5, speech_rate_max=1.6)
        fitted = _fitted(request, V41)
        self.assertIs(fitted.speech_rate, True)
        self.assertEqual((fitted.speech_rate_min, fitted.speech_rate_max), (0.7, 1.35))

    def test_script_assistant_project_rate_is_kept_and_read_clamped(self) -> None:
        request = ScriptAssistantRequest(**BASE, operation="insert", scene_id="scene-a", character_ids=["cast-a"],
                                         instruction="続ける", speech_rate=2.0)
        fitted = _fitted(request, V41)
        self.assertEqual(fitted.speech_rate, 2.0)
        self.assertEqual(request_speech_rate(fitted), 1.35)
        self.assertEqual(request_speech_rate(_fitted(request, V5)), 2.0)

    def test_ai_inserted_row_without_its_own_rate_stores_the_unclamped_project_rate(self) -> None:
        request = _fitted(ScriptAssistantRequest(**BASE, operation="insert", scene_id="scene-a", character_ids=["cast-a"],
                                                 instruction="続ける", speech_rate=1.8), V41)
        rows = _direct_rows(request, [{"character_id": "cast-a", "text": "おはよう", "integrated_direction": {}},
                                      {"character_id": "cast-a", "text": "またね", "integrated_direction": {"rate": "1.6"}}], [])
        self.assertEqual([row["speechRate"] for row in rows], [1.8, 1.35])  # a rate the AI wrote is clamped

    def test_prompt_states_the_engine_range(self) -> None:
        rules = performance_direction_prompt_rules(performance_direction_policy(
            _fitted(_draft(performance_speech_rate_min=0.5, performance_speech_rate_max=2.0), V41)))
        self.assertIn("rateは0.70〜1.35", rules)
        line_v41 = deps.LineAssistantRequest(**BASE, scene_id="s", character_id="c", instruction="一言")
        self.assertIn("rateは0.70〜1.35", performance_direction_prompt_rules(performance_direction_policy(_fitted(line_v41, V41))))
        line_v5 = performance_direction_policy(_fitted(line_v41, V5))
        self.assertEqual((line_v5.speech_rate_min, line_v5.speech_rate_max), (0.5, 2.0))


class LlmAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = performance_direction_policy(_fitted(_draft(), V41))
        self.row = {"text": "おはようございます。"}

    def _apply(self, raw: str) -> dict:
        return apply_performance_direction(self.policy, self.row, parse_direction_values(raw), character_id="cast-a")

    def test_out_of_range_rate_is_clamped_and_siblings_are_kept(self) -> None:
        fast = self._apply("rate=1.60|gap=0.50|direction=明るく")
        self.assertEqual((fast["speechRate"], fast["gapSeconds"], fast["stageDirection"]), (1.35, 0.5, "明るく"))
        slow = self._apply("rate=0.50|gap=0.80|direction=静かに")
        self.assertEqual((slow["speechRate"], slow["gapSeconds"], slow["stageDirection"]), (0.7, 0.8, "静かに"))

    def test_recorded_malformed_rate_drops_only_the_rate(self) -> None:
        patch_ = self._apply(RECORDED_MALFORMED_RATE)
        self.assertNotIn("speechRate", patch_)
        self.assertEqual((patch_["gapSeconds"], patch_["stageDirection"]), (0.8, "穏やかに"))

    def test_v5_keeps_its_wider_range(self) -> None:
        policy = performance_direction_policy(_fitted(_draft(performance_speech_rate_min=0.5, performance_speech_rate_max=2.0), V5))
        values = parse_direction_values("rate=1.60|gap=0.50", tags=True)
        self.assertEqual(apply_performance_direction(policy, self.row, values, character_id="cast-a")["speechRate"], 1.6)


class GenerationTests(unittest.TestCase):
    def _timing(self, capabilities, line, settings):
        project = {"settings": settings, "scenes": [{"lines": [line]}]}
        before = copy.deepcopy(project)
        with patch(CAPS, return_value=capabilities):
            rate, _ = line_speech_timing(project, line)
        self.assertEqual(project, before)  # the stored values are never rewritten
        return rate

    def test_stored_values_outside_the_range_are_clamped_only_when_used(self) -> None:
        self.assertEqual(self._timing(V41, {"id": "a", "speechRate": 1.8}, {"speechRate": 1.2}), 1.35)
        self.assertEqual(self._timing(V41, {"id": "a"}, {"speechRate": 0.5}), 0.7)
        self.assertEqual(self._timing(V5, {"id": "a", "speechRate": 1.8}, {"speechRate": 1.2}), 1.8)

    def test_every_v41_synthesis_sends_the_clamped_rate(self) -> None:
        def scale(rate):
            return inference.synthesis_request(
                text="本文", caption=None, output="out.wav", seed=1, ref_wav=None, quality="fast",
                generation_settings={"speechRate": rate}, num_candidates=1, lora_adapter=None, capabilities=V41,
            )["durationScale"]
        self.assertEqual((scale(2.0), scale(0.5), scale("x")), (0.7407, 1.4286, 0.8333))

    def test_voice_design_records_the_rate_it_sends(self) -> None:
        request = CandidateRequest(keywords="落ち着いた女性", speech_rate=2.0)
        self.assertEqual(candidate_inputs(request, {}, V41, "落ち着いた女性").speech_rate, 1.35)
        self.assertEqual(candidate_inputs(request, {}, V5, "落ち着いた女性").speech_rate, 2.0)

    def test_estimate_reads_the_clamped_rate(self) -> None:
        scenes = [{"lines": [{"text": "あ" * 55, "speechRate": 2.0}]}]
        self.assertAlmostEqual(estimated_draft_seconds(scenes), 55 / (5.5 * 1.35), places=1)


if __name__ == "__main__":
    unittest.main()
