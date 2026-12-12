from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from server import app as _app  # noqa: F401
from server.modules import export_service, inference
from server.modules.tts_catalog import capability_fields

V5 = {**capability_fields("v5", True), "supportsRuntimeCfg": True}
V41 = {**capability_fields("v41", True), "supportsRuntimeCfg": True}


def build(capabilities, *, caption="静かに", ref_wav=None, settings=None, role=None):
    extra = {} if role is None else {"caption_role": role}
    return inference.synthesis_request(
        text="本文", caption=caption, output="out.wav", seed=7, ref_wav=ref_wav, quality="fast",
        generation_settings=settings, num_candidates=2, lora_adapter=None, capabilities=capabilities, **extra,
    )


class V41RequestTests(unittest.TestCase):
    def test_v41_request_is_unchanged(self) -> None:
        settings = {"textCfg": 2.5, "voiceCfg": 4.0, "captionCfg": 1.5, "steps": 20, "speechRate": 1.0}
        self.assertEqual(build(V41, ref_wav="ref.wav", settings=settings), {
            "operation": "synthesize", "text": "本文", "caption": "静かに", "output": "out.wav", "seed": 7,
            "refWav": "ref.wav", "steps": 20, "durationScale": 1.0, "seconds": None, "numCandidates": 2,
            "loraAdapter": None, "textCfg": 2.5, "voiceCfg": 4.0, "captionCfg": 1.5, "schedule": "sway",
        })


class V5RequestTests(unittest.TestCase):
    def test_v5_style_caption_with_reference(self) -> None:
        request = build(V5, ref_wav="ref.wav", settings={"steps": 12, "speechRate": 1.0})
        self.assertEqual(request["styleCaption"], "静かに")
        self.assertIsNone(request["voiceCaption"])
        self.assertEqual(request["refWav"], "ref.wav")
        self.assertNotIn("caption", request)
        self.assertEqual(request["steps"], 12)
        self.assertEqual(request["operation"], "synthesize")
        self.assertIsNone(request["loraAdapter"])
        self.assertEqual(request["schedule"], "sway")

    def test_v5_voice_caption_without_reference(self) -> None:
        request = build(V5, role="voice")
        self.assertEqual(request["voiceCaption"], "静かに")
        self.assertIsNone(request["styleCaption"])
        self.assertIsNone(request["refWav"])

    def test_v5_voice_caption_with_reference_is_409(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            build(V5, role="voice", ref_wav="ref.wav")
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(caught.exception.detail, "声の指定と基準ボイスは同時に使えません。")

    def test_v5_cfg_defaults_from_capabilities(self) -> None:
        self.assertEqual(build(V5)["cfg"], {"text": 3.0, "speaker": 5.0, "voice": 3.0, "style": 5.0, "tag": 5.0})

    def test_v5_cfg_falls_back_to_upstream_defaults_without_capability_scales(self) -> None:
        expected = {"text": 3.0, "speaker": 5.0, "voice": 3.0, "style": 5.0, "tag": 5.0}
        self.assertEqual(build({**V5, "cfgScales": []})["cfg"], expected)
        partial = {**V5, "cfgScales": [{"key": "textCfg", "default": 4.0, "scope": "line"}]}
        self.assertEqual(build(partial)["cfg"], {**expected, "text": 4.0})

    def test_v5_cfg_overrides_map_keys(self) -> None:
        settings = {"textCfg": 1.0, "voiceCfg": 2.0, "voiceCaptionCfg": 4.0, "styleCfg": 6.0, "tagCfg": 7.0}
        self.assertEqual(build(V5, settings=settings)["cfg"], {"text": 1.0, "speaker": 2.0, "voice": 4.0, "style": 6.0, "tag": 7.0})

    def test_signature_v41_unchanged_and_v5_includes_new_cfg(self) -> None:
        line = {"id": "l1", "text": "本文", "styleCfg": 6.0, "tagCfg": 7.0}
        project = {"settings": {}, "characters": [], "ttsSelection": {}}
        def sampling(capabilities, item):
            with patch("server.modules.tts_registry.model_capabilities_for_selection", return_value=capabilities):
                return json.loads(export_service.line_render_signature(project, item))["sampling"]
        self.assertNotIn("styleCfg", sampling(V41, line))
        self.assertNotIn("tagCfg", sampling(V41, line))
        v5 = sampling(V5, line)
        self.assertEqual((v5["styleCfg"], v5["tagCfg"]), (6.0, 7.0))
        self.assertEqual(sampling(V5, {**line, "styleCfg": None, "tagCfg": None})["styleCfg"], 5.0)


if __name__ == "__main__":
    unittest.main()
