"""Voice Design voice/style split: captions, guidance placement and the step-3 guidance fields."""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from server.app import CandidateRequest
from server.modules.voice_design import VoiceDesignModel, inference_caption, voice_design_keywords
from server.modules.voice_design_inputs import EMOTION_STYLE_CAPTIONS
from test_voice_design_v5_candidates import V41_CAPS, V5_CAPS, Harness

DESIGN = {
    "age": "20代", "gender": "女性", "pitch": "低い", "qualities": ["ハスキー"], "style": "穏やか",
    "notes": "少しかすれた声", "styleNotes": "ゆっくり落ち着いて",
}
VOICE_PART = "20代の声。女性の声。低い声。ハスキーな声質。少しかすれた声。"


def baseline(design: dict | None = DESIGN, **changes) -> CandidateRequest:
    return CandidateRequest(sample_text="こんにちは。よろしくお願いします。", count=1, voice_design=design, **changes)


def emotion(**changes) -> CandidateRequest:
    return CandidateRequest(
        kind="emotion", emotion="joy", reference_candidate_id="baseline-1", sample_text="わあ、嬉しいです！", count=1,
        voice_design=DESIGN, **changes,
    )


class ModelTests(unittest.TestCase):
    def test_style_notes_default_to_empty_and_are_left_out_of_the_stored_shape_when_empty(self) -> None:
        design = VoiceDesignModel(notes="n")
        self.assertEqual(design.styleNotes, "")
        self.assertNotIn("styleNotes", design.model_dump())
        self.assertEqual(VoiceDesignModel(styleNotes="s").model_dump()["styleNotes"], "s")

    def test_style_notes_are_limited_to_600_characters(self) -> None:
        VoiceDesignModel(styleNotes="あ" * 600)
        with self.assertRaises(ValidationError):
            VoiceDesignModel(styleNotes="あ" * 601)

    def test_two_full_notes_pass_the_request_contract_whatever_the_combined_keywords_length(self) -> None:
        design = {**DESIGN, "notes": "あ" * 600, "styleNotes": "い" * 600}
        combined = voice_design_keywords(design)
        self.assertGreater(len(combined), 1200)
        request = baseline(design, keywords=combined)
        self.assertEqual(len(request.voice_design.notes) + len(request.voice_design.styleNotes), 1200)

    def test_keywords_only_requests_keep_the_legacy_1000_character_limit(self) -> None:
        CandidateRequest(keywords="あ" * 1000, sample_text="こんにちは。よろしくお願いします。", count=1)
        with self.assertRaises(ValidationError):
            CandidateRequest(keywords="あ" * 1001, sample_text="こんにちは。よろしくお願いします。", count=1)

    def test_a_design_note_over_600_characters_is_still_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            baseline({**DESIGN, "notes": "あ" * 601}, keywords="短い")

    def test_the_v41_caption_appends_style_notes_after_notes(self) -> None:
        text = voice_design_keywords(DESIGN)
        self.assertEqual(text, "20代の声。女性の声。低い声。ハスキーな声質。穏やか話し方。少しかすれた声。ゆっくり落ち着いて。")
        self.assertEqual(voice_design_keywords({**DESIGN, "styleNotes": ""}), voice_design_keywords({k: v for k, v in DESIGN.items() if k != "styleNotes"}))

    def test_a_request_with_only_style_notes_is_a_valid_design(self) -> None:
        self.assertEqual(baseline({"styleNotes": "はきはきと"}).voice_design.styleNotes, "はきはきと")


class V5BaselineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_voice_and_style_captions_are_sent_apart(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        harness.create(baseline())
        sent = harness.requests[0]
        self.assertEqual(sent["voiceCaption"], inference_caption(VOICE_PART))
        self.assertEqual(sent["styleCaption"], "穏やか話し方。ゆっくり落ち着いて。")
        self.assertIsNone(sent["refWav"])

    def test_the_normal_pitch_reads_as_one_natural_sentence(self) -> None:
        design = {**DESIGN, "pitch": "普通", "notes": "", "styleNotes": ""}
        self.assertIn("普通の高さの声。", voice_design_keywords(design))
        self.assertNotIn("普通声", voice_design_keywords(design))
        sent = Harness(self.root, V5_CAPS)
        sent.create(baseline(design))
        self.assertEqual(sent.requests[0]["voiceCaption"], inference_caption("20代の声。女性の声。普通の高さの声。ハスキーな声質。"))
        self.assertEqual(VoiceDesignModel(**design).pitch, "普通")
        self.assertEqual(voice_design_keywords({**design, "pitch": "やや低い"}), "20代の声。女性の声。やや低い声。ハスキーな声質。穏やか話し方。")

    def test_the_style_caption_is_left_out_when_both_style_parts_are_empty(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        harness.create(baseline({**DESIGN, "style": None, "styleNotes": ""}))
        self.assertIsNone(harness.requests[0]["styleCaption"])
        self.assertNotIn("style_caption", harness.calls[0])

    def test_style_notes_alone_make_the_style_caption(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        harness.create(baseline({**DESIGN, "style": None}))
        self.assertEqual(harness.requests[0]["styleCaption"], "ゆっくり落ち着いて。")

    def test_the_four_baseline_scales_are_sent_and_stored(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        result = harness.create(baseline(text_cfg=2.0, caption_cfg=4.0, style_cfg=7.0, tag_cfg=1.5))
        cfg = harness.requests[0]["cfg"]
        self.assertEqual((cfg["text"], cfg["voice"], cfg["style"], cfg["tag"]), (2.0, 4.0, 7.0, 1.5))
        candidate = result["candidates"][0]
        self.assertEqual((candidate["textCfg"], candidate["voiceCaptionCfg"], candidate["styleCfg"], candidate["tagCfg"]), (2.0, 4.0, 7.0, 1.5))

    def test_a_request_without_style_and_tag_scales_keeps_the_project_values(self) -> None:
        harness = Harness(self.root, V5_CAPS, {"styleCfg": 6.5, "tagCfg": 2.0})
        result = harness.create(baseline())
        self.assertEqual((harness.requests[0]["cfg"]["style"], harness.requests[0]["cfg"]["tag"]), (6.5, 2.0))
        self.assertNotIn("styleCfg", result["candidates"][0])


class EmotionGuidanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_v5_emotion_takes_the_three_step3_values(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        result = harness.create(emotion(emotion_voice_cfg=4.0, style_cfg=7.5, tag_cfg=2.5))
        cfg = harness.requests[0]["cfg"]
        self.assertEqual((cfg["speaker"], cfg["style"], cfg["tag"], cfg["text"]), (4.0, 7.5, 2.5, 2.5))
        candidate = result["candidates"][0]
        self.assertEqual((candidate["voiceCfg"], candidate["styleCfg"], candidate["tagCfg"]), (4.0, 7.5, 2.5))
        self.assertEqual(harness.requests[0]["styleCaption"], EMOTION_STYLE_CAPTIONS["joy"])
        self.assertIsNone(harness.requests[0]["voiceCaption"])

    def test_v5_emotion_without_the_fields_keeps_3_6_6(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        harness.create(emotion())
        cfg = harness.requests[0]["cfg"]
        self.assertEqual((cfg["speaker"], cfg["style"], cfg["tag"]), (3.0, 6.0, 6.0))

    def test_v41_emotion_follows_the_step3_value_or_else_the_baseline(self) -> None:
        harness = Harness(self.root, V41_CAPS)
        harness.create(emotion(emotion_voice_cfg=2.0))
        self.assertEqual(harness.requests[0]["voiceCfg"], 2.0)
        plain = Harness(self.root, V41_CAPS)
        plain.create(emotion())
        self.assertEqual(plain.requests[0]["voiceCfg"], 4.5)

    def test_v41_ignores_style_and_tag_scales(self) -> None:
        harness = Harness(self.root, V41_CAPS)
        result = harness.create(emotion(style_cfg=9.0, tag_cfg=9.0))
        self.assertNotIn("styleCfg", result["candidates"][0])
        self.assertNotIn("styleCfg", harness.requests[0])

    def test_a_model_without_runtime_cfg_sends_no_scales(self) -> None:
        caps = {**V5_CAPS, "supportsRuntimeCfg": False}
        harness = Harness(self.root, caps)
        result = harness.create(emotion(emotion_voice_cfg=4.0, style_cfg=7.0, tag_cfg=7.0))
        for key in ("voiceCfg", "styleCfg", "tagCfg"):
            self.assertNotIn(key, result["candidates"][0])


if __name__ == "__main__":
    unittest.main()
