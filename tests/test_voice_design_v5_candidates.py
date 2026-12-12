"""v5 Voice Design candidate inputs: baseline = voice caption, emotion = reference + fixed style caption."""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from contextlib import ExitStack
from itertools import count
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import CandidateRequest
from server.modules import inference
from server.modules.annotation_filter import text_for_model
from server.app import SaveVoiceDesignRequest
from server.modules.character_routes import create_candidates, save_voice_design
from server.modules.tts_catalog import capability_fields
from server.modules.voice_design import VOICE_DESIGN_AUDIO_QUALITY_SUFFIX
from server.modules.voice_design_inputs import EMOTION_STYLE_CAPTIONS
from test_lora_inputs import wav_bytes

BASE = {"voiceDesign": True, "combinedReferenceCaption": True, "supportsRuntimeCfg": True}
V5_CAPS = {**BASE, **capability_fields("v5", True)}
V41_CAPS = {**BASE, **capability_fields("v41", True)}
MEANFLOW_CAPS = {**BASE, **capability_fields("v41", False), "supportsRuntimeCfg": False}


class Harness:
    def __init__(self, root: Path, caps: dict[str, Any], settings: dict[str, Any] | None = None, candidates=None):
        self.root, self.caps = root, caps
        baseline = root / "baseline.wav"
        baseline.write_bytes(wav_bytes(1))
        self.baseline = baseline
        self.project = {"settings": settings or {}, "candidates": candidates if candidates is not None else [{
            "id": "baseline-1", "kind": "baseline", "file": str(baseline), "speechRate": 1.1,
            "textCfg": 2.5, "voiceCfg": 4.5, "captionCfg": 3.5,
        }]}
        self.calls: list[dict[str, Any]] = []
        self.requests: list[dict[str, Any]] = []

    def run(self, **kwargs: Any) -> list[Path]:
        self.calls.append(kwargs)
        output = kwargs["output"]
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(wav_bytes(1))
        self.requests.append(inference.synthesis_request(
            text=kwargs["text"], caption=kwargs["caption"], output="out", seed=0,
            ref_wav=None if kwargs["ref_wav"] is None else "ref.wav", quality=kwargs["quality"],
            generation_settings=kwargs["generation_settings"], num_candidates=kwargs["num_candidates"],
            lora_adapter=None, capabilities=self.caps,
            **{key: kwargs[key] for key in ("caption_role", "style_caption") if key in kwargs},
        ))
        return [output]

    def create(self, request: CandidateRequest) -> dict[str, Any]:
        ids = count(1)
        with ExitStack() as stack:
            for target, kwargs in (
                ("tts_registry.selected_model_capabilities", {"return_value": self.caps}),
                ("tts_registry.model_capabilities_for_selection", {"return_value": self.caps}),
                ("project_repository.read_project", {"side_effect": lambda: json.loads(json.dumps(self.project))}),
                ("project_repository.write_project", {}),
                ("inference.run_irodori", {"side_effect": self.run}),
                ("pronunciation_dictionary.apply_pronunciation_dictionary", {"side_effect": lambda text, _c: text}),
                ("export_service.require_tts_available", {}),
                ("constants.MEDIA_ROOT", {"new": self.root / "media"}),
                ("common.new_id", {"side_effect": lambda prefix: f"{prefix}-{next(ids)}"}),
                ("character_profiles.media_url", {"return_value": "/api/media/candidates/x.wav"}),
                ("voice_reference.validate_voice_design_clip", {"return_value": 4.2}),
            ):
                stack.enter_context(patch(f"server.modules.{target}", **kwargs))
            return create_candidates(request)


def baseline_request(**changes: Any) -> CandidateRequest:
    return CandidateRequest(keywords="落ち着いた声", sample_text="こんにちは。よろしくお願いします。", **{"count": 1, **changes})


def emotion_request(emotion: str = "joy", **changes: Any) -> CandidateRequest:
    return CandidateRequest(keywords="落ち着いた声", kind="emotion", emotion=emotion,
                            reference_candidate_id="baseline-1", sample_text="わあ、嬉しいです！", **{"count": 1, **changes})


class V5CandidateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_baseline_sends_the_voice_caption_once_with_the_voice_scale(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        result = harness.create(baseline_request(caption_cfg=4.2))
        sent = harness.requests[0]
        self.assertEqual(sent["voiceCaption"].count(VOICE_DESIGN_AUDIO_QUALITY_SUFFIX), 1)
        self.assertIsNone(sent["styleCaption"])
        self.assertIsNone(sent["refWav"])
        self.assertEqual(sent["cfg"]["voice"], 4.2)
        candidate = result["candidates"][0]
        self.assertEqual(candidate["voiceCaptionCfg"], 4.2)
        self.assertNotIn("captionCfg", candidate)

    def test_baseline_voice_scale_defaults_and_project_style_and_tag_scales(self) -> None:
        harness = Harness(self.root, V5_CAPS, {"styleCfg": 6.5, "tagCfg": 2.0})
        harness.create(baseline_request())
        self.assertEqual(harness.requests[0]["cfg"]["voice"], 3.0)
        self.assertEqual((harness.requests[0]["cfg"]["style"], harness.requests[0]["cfg"]["tag"]), (6.5, 2.0))
        plain = Harness(self.root, V5_CAPS)
        plain.create(baseline_request())
        self.assertEqual((plain.requests[0]["cfg"]["style"], plain.requests[0]["cfg"]["tag"]), (5.0, 5.0))

    def test_emotion_uses_the_baseline_wav_and_a_fixed_style_caption_only(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        result = harness.create(emotion_request("joy"))
        sent = harness.requests[0]
        self.assertEqual(sent["refWav"], "ref.wav")
        self.assertEqual(harness.calls[0]["ref_wav"], harness.baseline.resolve())
        self.assertIsNone(sent["voiceCaption"])
        self.assertEqual(sent["styleCaption"], EMOTION_STYLE_CAPTIONS["joy"])
        self.assertNotIn(VOICE_DESIGN_AUDIO_QUALITY_SUFFIX, sent["styleCaption"])
        self.assertEqual((sent["cfg"]["text"], sent["cfg"]["speaker"]), (2.5, 3.0))
        self.assertEqual((sent["cfg"]["style"], sent["cfg"]["tag"]), (6.0, 6.0))
        self.assertEqual((result["candidates"][0]["voiceCfg"], result["candidates"][0]["textCfg"]), (3.0, 2.5))
        self.assertEqual((result["candidates"][0]["styleCfg"], result["candidates"][0]["tagCfg"]), (6.0, 6.0))
        self.assertEqual(result["candidates"][0]["speechRate"], 1.1)

    def test_emotion_guidance_ignores_project_style_and_tag_scales(self) -> None:
        harness = Harness(self.root, V5_CAPS, {"styleCfg": 2.0, "tagCfg": 9.0})
        harness.create(emotion_request("anger"))
        self.assertEqual((harness.requests[0]["cfg"]["style"], harness.requests[0]["cfg"]["tag"]), (6.0, 6.0))

    def test_every_emotion_has_its_own_caption(self) -> None:
        self.assertEqual(set(EMOTION_STYLE_CAPTIONS), {"normal", "joy", "anger", "sorrow", "delight"})
        self.assertEqual(len(set(EMOTION_STYLE_CAPTIONS.values())), 5)

    def test_a_v41_baseline_does_not_leak_its_caption_scale_into_a_v5_emotion(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        result = harness.create(emotion_request("anger"))
        candidate = result["candidates"][0]
        self.assertNotIn("captionCfg", candidate)
        self.assertNotIn("voiceCaptionCfg", candidate)
        self.assertEqual(harness.calls[0]["generation_settings"].get("captionCfg"), None)
        self.assertEqual(harness.requests[0]["cfg"]["voice"], 3.0)

    def test_v5_trial_line_drops_emoji_but_keeps_tags_and_the_stored_text(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        result = harness.create(CandidateRequest(keywords="声", sample_text="[shy]こんにちは😊", count=1))
        self.assertEqual(harness.requests[0]["text"], "[shy]こんにちは")
        self.assertEqual(result["candidates"][0]["sampleText"], "[shy]こんにちは😊")

    def test_v41_trial_line_drops_tags_and_keeps_the_stored_text(self) -> None:
        harness = Harness(self.root, V41_CAPS)
        result = harness.create(CandidateRequest(keywords="声", sample_text="<whisper>こんにちは</whisper>", count=1))
        self.assertEqual(harness.requests[0]["text"], "こんにちは")
        self.assertEqual(result["candidates"][0]["sampleText"], "<whisper>こんにちは</whisper>")

    def test_v41_candidates_keep_the_three_scale_keys(self) -> None:
        harness = Harness(self.root, V41_CAPS)
        result = harness.create(baseline_request(caption_cfg=4.2))
        self.assertEqual(result["candidates"][0]["captionCfg"], 4.2)
        self.assertNotIn("voiceCaptionCfg", result["candidates"][0])
        self.assertNotIn("caption_role", harness.calls[0])

    def test_a_model_without_runtime_cfg_stores_and_sends_no_scales(self) -> None:
        harness = Harness(self.root, MEANFLOW_CAPS)
        result = harness.create(baseline_request())
        candidate = result["candidates"][0]
        for key in ("textCfg", "voiceCfg", "captionCfg", "voiceCaptionCfg"):
            self.assertNotIn(key, candidate)
        for key in ("textCfg", "voiceCfg", "captionCfg"):
            self.assertNotIn(key, harness.calls[0]["generation_settings"])

    def test_a_cast_saved_from_v5_candidates_is_used_as_reference_plus_style_caption(self) -> None:
        harness = Harness(self.root, V5_CAPS)
        baseline = harness.project["candidates"][0]
        emotions = {}
        for emotion in ("normal", "joy", "anger", "sorrow", "delight"):
            made = harness.create(emotion_request(emotion))["candidates"][0]
            made["id"] = f"emotion-{emotion}"
            emotions[emotion] = made["id"]
            harness.project["candidates"].append(made)
        saved: list[dict[str, Any]] = []
        media = self.root / "global"
        with ExitStack() as stack:
            stack.enter_context(patch("server.modules.project_repository.read_project", side_effect=lambda: json.loads(json.dumps(harness.project))))
            stack.enter_context(patch("server.modules.project_repository.write_project"))
            stack.enter_context(patch("server.modules.constants.GLOBAL_MEDIA_ROOT", media))
            stack.enter_context(patch("server.modules.voice_reference.validate_voice_design_clip", return_value=4.2))
            stack.enter_context(patch("server.modules.project_repository.read_global_characters", return_value=[]))
            stack.enter_context(patch("server.modules.project_repository.write_global_characters", side_effect=saved.append))
            result = save_voice_design(SaveVoiceDesignRequest(
                baseline_candidate_id=baseline["id"], emotion_candidate_ids=emotions, name="テスト",
                voice_keywords="落ち着いた声"))
        reference = Path(result["character"]["referenceFile"])
        self.assertTrue(reference.is_file())
        request = inference.synthesis_request(
            text=text_for_model("[shy]こんにちは", "tags"), caption="小声で", output="out", seed=1,
            ref_wav=str(reference), quality="fast", generation_settings={}, num_candidates=1,
            lora_adapter=None, capabilities=V5_CAPS,
        )
        self.assertEqual(request["refWav"], str(reference))
        self.assertEqual(request["styleCaption"], "小声で")
        self.assertEqual(request["text"], "[shy]こんにちは")
        self.assertIsNone(request["voiceCaption"])

    def test_character_routes_stays_under_the_size_limit(self) -> None:
        path = Path(__file__).parents[1] / "server" / "modules" / "character_routes.py"
        self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 487)


if __name__ == "__main__":
    unittest.main()
