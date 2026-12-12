"""Characterization of the v4.1 Voice Design requests, prompts and parser results.

The fixture `tests/fixtures/voice-design-v41.json` was written once from the
unchanged v4.1 code. Stage 5 (Voice Design on v5) must keep every value
byte-identical; a diff here is a regression to fix in code, never a reason to
regenerate.
"""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import re
import tempfile
import unittest
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fastapi import HTTPException

from server.app import CandidateRequest, VoiceDesignSuggestionRequest
from server.modules import inference
from server.modules.character_routes import create_candidates
from server.modules.llm_response_formatters import parse_voice_design
from server.modules.llm_voice_design_parser import clean_voice_design_text
from server.modules.suggestions import suggest_voice_design_completion
from server.modules.tts_catalog import capability_fields
from server.modules.voice_design import inference_caption, voice_design_keywords

FIXTURE = Path(__file__).parent / "fixtures" / "voice-design-v41.json"
V41_CAPS = {
    **capability_fields("v41", True), "supportsRuntimeCfg": True, "voiceDesign": True, "combinedReferenceCaption": True,
}
SUGGESTION_REQUEST = {
    "base_url": "http://127.0.0.1:9999/v1", "model": "test-model", "keywords": "穏やかな大人の女性",
    "character_context": "喫茶店の店主。",
}
COMPLETE = {
    "AGE": "20代", "GENDER": "女性", "PITCH": "低い", "QUALITY": "透明感のある、太い", "STYLE": "穏やか",
    "NOTES": "語尾はやわらかく", "BASELINE_TEXT": "こんにちは。今日は穏やかにお話しします。",
    "NORMAL_TEXT": "今日は😊いつもどおり、落ち着いて進めましょう。",
    "JOY_TEXT": "わあ、😊とても嬉しいです！", "ANGER_TEXT": "それは、😠見過ごせません。",
    "SORROW_TEXT": "少しだけ、😢寂しくなりました。", "DELIGHT_TEXT": "やった、🥰素敵ですね。",
}
CANNED_RECORDS = {
    "complete": COMPLETE,
    "age_and_joy_only": {"AGE": "30代", "JOY_TEXT": "わあ、😊嬉しいな。"},
    "unknown_quality": {"AGE": "20代", "QUALITY": "透明感のある、存在しない声質、太い"},
    "emoji_run": {"JOY_TEXT": "やった📢、すごいね😊😊😊😊😊"},
    "english_notes": {"AGE": "20代", "NOTES": "Calm and gentle voice with a slow pace", "JOY_TEXT": "わあ、嬉しい。"},
    "nothing_usable": {"AGE": "不明", "NOTES": "Calm voice", "JOY_TEXT": "OK"},
}
PARSER_INPUTS = [
    '{"VOICE_KEYWORDS": "落ち着いた女性の声。", "BASELINE_TEXT": "こんにちは、今日もよろしくお願いします。"}',
    '{"voice_keywords": "元気な男の子の声。", "sample_text": "今日はいい天気だね。"}',
    "VOICE_KEYWORDS|穏やかな声。|BASELINE_TEXT|こんにちは、よろしくお願いします。|JOY_TEXT|わあ、嬉しい！",
    "VOICE_KEYWORDS|低い声。\nBASELINE_TEXT|こんにちは。\nVOICE_KEYWORDS|高い声。\nJOY_TEXT|わあ、嬉しい！",
    "VOICE_KEYWORDS|低い声。\nBASELINE_TEXT|こんにちは、よろしくお願いします。\nJOY_TEXT|わあ、嬉",
    "VOICE_KEYWORDS|エコーを使わない声。\nBASELINE_TEXT|こんにちは、よろしくお願いします。",
]
CLEAN_INPUTS = [
    "今日は😊いつもどおり、落ち着いて進めましょう。",
    "わあ、📢嬉しいです！😊😊😊",
    "同じ文です。同じ文です。ありがとう😭",
]
DESIGNS = [
    {"age": "20代", "gender": "女性", "pitch": "低い", "qualities": ["ハスキー", "太い"], "style": "穏やか", "notes": "語尾はやわらかく"},
    {"age": None, "gender": "男の子", "pitch": None, "qualities": [], "style": "快活", "notes": "元気です！"},
    {"notes": "コンデンサーマイクで近接収録したような、クリアで明瞭な音質。"},
]


def _stable_sets(prompt: str) -> str:
    """The prompt prints Python sets whose order follows the hash seed; sort their members, nothing else."""
    def ordered(match: re.Match[str]) -> str:
        return "{" + ", ".join(sorted(match.group(1).split(", "))) + "}"

    return re.sub(r"\{('[^{}]*')\}", ordered, prompt)


def _suggestion() -> dict[str, Any]:
    captured: dict[str, Any] = {}
    records = {"rows": []}

    def complete(request: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return SimpleNamespace(records=records["rows"])

    results: dict[str, Any] = {}
    for name, fields in CANNED_RECORDS.items():
        records["rows"] = [{"field": key, "value": value} for key, value in fields.items()]
        with (
            patch("server.modules.llm_completion_service.complete_records", side_effect=complete),
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/scena-voice-design-golden")),
        ):
            try:
                results[name] = suggest_voice_design_completion(VoiceDesignSuggestionRequest(**SUGGESTION_REQUEST))
            except HTTPException as error:
                results[name] = {"status": error.status_code, "detail": error.detail}
    contract = captured["contract"]
    return {
        "system": _stable_sets(captured["system"]),
        "user": captured["user"],
        "contract": {
            "name": contract.name, "version": contract.version, "schema": contract.schema,
            "legacy_suffix": contract.legacy_suffix, "owner_key": contract.owner_key, "fields": sorted(contract.aliases),
        },
        "results": results,
    }


def _candidate_requests() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        baseline_wav = root / "baseline.wav"
        baseline_wav.write_bytes(b"RIFF fixture baseline")
        ids = count(1)
        project: dict[str, Any] = {
            "settings": {},
            "candidates": [{
                "id": "baseline-1", "kind": "baseline", "file": str(baseline_wav), "speechRate": 1.1,
                "textCfg": 2.5, "voiceCfg": 4.5, "captionCfg": 3.5,
            }],
        }
        sent: list[dict[str, Any]] = []

        def run(**kwargs: Any) -> list[Path]:
            output = kwargs["output"]
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"RIFF generated")
            request = inference.synthesis_request(
                text=kwargs["text"], caption=kwargs["caption"], output="<output>", seed=0,
                ref_wav=None if kwargs["ref_wav"] is None else "<baseline-wav>", quality=kwargs["quality"],
                generation_settings=kwargs["generation_settings"], num_candidates=kwargs["num_candidates"],
                lora_adapter=None, capabilities=V41_CAPS,
                **({"caption_role": kwargs["caption_role"]} if "caption_role" in kwargs else {}),
            )
            sent.append(request)
            return [output]

        def new_id(prefix: str) -> str:
            return f"{prefix}-{next(ids)}"

        requests = {
            "baseline": CandidateRequest(
                keywords="落ち着いた声", sample_text="こんにちは。よろしくお願いします。", count=1, caption_cfg=4.2),
            "emotion_joy": CandidateRequest(
                keywords="落ち着いた声", kind="emotion", emotion="joy", reference_candidate_id="baseline-1", sample_text="わあ、😊嬉しいです！",
                count=1, caption_cfg=4.2),
        }
        stored: dict[str, Any] = {}
        for name, request in requests.items():
            with (
                patch("server.modules.tts_registry.selected_model_capabilities", return_value=V41_CAPS),
                patch("server.modules.tts_registry.model_capabilities_for_selection", return_value=V41_CAPS),
                patch("server.modules.project_repository.read_project", side_effect=lambda: json.loads(json.dumps(project))),
                patch("server.modules.project_repository.write_project"),
                patch("server.modules.inference.run_irodori", side_effect=run),
                patch("server.modules.pronunciation_dictionary.apply_pronunciation_dictionary",
                      side_effect=lambda text, _caption: text),
                patch("server.modules.export_service.require_tts_available"),
                patch("server.modules.constants.MEDIA_ROOT", root / "media"),
                patch("server.modules.common.new_id", side_effect=new_id),
                patch("server.modules.character_profiles.media_url", return_value="/api/media/candidates/x.wav"),
                patch("server.modules.voice_reference.validate_voice_design_clip", return_value=4.2),
            ):
                result = create_candidates(request)
            stored[name] = [
                {key: item.get(key) for key in ("textCfg", "voiceCfg", "captionCfg", "speechRate")}
                for item in result["candidates"]
            ]
    return {"requests": {"baseline": sent[0], "emotion_joy": sent[-1]}, "stored": stored}


def build_golden() -> dict[str, Any]:
    return json.loads(json.dumps({
        "suggestion": _suggestion(),
        "parser": {"results": [{"raw": raw, "parsed": parse_voice_design(raw)} for raw in PARSER_INPUTS]},
        "clean": {"results": [
            {"key": key, "value": value, "cleaned": clean_voice_design_text(key, value, allowed={"😊", "😭"})}
            for key in ("NORMAL_TEXT", "JOY_TEXT") for value in CLEAN_INPUTS
        ]},
        "keywords": [
            {"keywords": voice_design_keywords(design), "caption": inference_caption(voice_design_keywords(design))}
            for design in DESIGNS
        ],
        "candidates": _candidate_requests(),
    }, ensure_ascii=False))


class VoiceDesignV41GoldenTests(unittest.TestCase):
    maxDiff = None

    def test_requests_prompts_and_parsers_match_the_pinned_fixture(self) -> None:
        expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
        actual = build_golden()
        self.assertEqual(sorted(actual), sorted(expected))
        for key in expected:
            with self.subTest(key=key):
                self.assertEqual(actual[key], expected[key])


if __name__ == "__main__":
    unittest.main()
