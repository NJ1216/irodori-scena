from __future__ import annotations

import scena_test_isolation  # noqa: F401
import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from audio_fixtures import write_silence
from server.app import app  # noqa: F401  (registers the backend dependencies)
from server.modules import character_routes, inference, project_repository
from server.modules.voice_design import CandidateRequest
from server.modules.script_routes import create_line_take
from server.modules.tts_catalog import capability_fields

V5 = {**capability_fields("v5", True), "supportsRuntimeCfg": True}
V41 = {**capability_fields("v41", True), "supportsRuntimeCfg": True}


class FakeWorker:
    """Stands in for the worker process: records the request and writes a WAV."""

    def __init__(self) -> None:
        self.requests: list[dict] = []

    def __call__(self, engine, request, *, background, should_cancel=None):
        self.requests.append(request)
        write_silence(Path(request["output"]))
        return {"outputs": [request["output"]], "execution": {"optimizationProfile": "upstream-eager"}}


def generate_line(capabilities: dict, line_extra: dict | None = None, *, with_take: bool = False, project_settings: dict | None = None, restore_take: dict | None = None, all_requests: bool = False):
    """Run the real create_line_take and inference request building against a fake worker."""
    worker = FakeWorker()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        reference = root / "reference.wav"
        write_silence(reference)
        line = {"id": "line", "characterId": "cast", "text": "[shy]こんにちは", "stageDirection": "落ち着いて", **(line_extra or {})}
        project = {
            "settings": {"seed": 5, "speechRate": 1.0, "steps": 12, **(project_settings or {})},
            "characters": [{"id": "cast", "referenceFile": str(reference)}],
            "scenes": [{"lines": [line]}],
        }
        with (
            patch("server.modules.constants.MEDIA_ROOT", root / "media"),
            patch("server.modules.tts_registry.model_capabilities_for_selection", return_value=capabilities),
            patch("server.modules.tts_registry.selected_model_capabilities", return_value=capabilities),
            patch("server.modules.inference.engine_dir", return_value=root),
            patch("server.modules.inference._selected_model", return_value={}),
            patch("server.modules.inference._exchange_with_selected_worker", side_effect=worker),
            patch("server.modules.inference.run_irodori", side_effect=inference._run_irodori),
            patch("server.modules.script_routes._validate_take_restoration_configuration"),
            patch("server.modules.script_routes.validate_take_execution"),
        ):
            take = create_line_take(project, line, "fast", take_id="take", restore_take=restore_take)
    if all_requests:
        return worker.requests, take
    assert len(worker.requests) == 1
    return (worker.requests[0], take) if with_take else worker.requests[0]


class LineGenerationRequestTests(unittest.TestCase):
    def test_v5_line_reaches_the_worker_with_style_caption_and_five_scales(self) -> None:
        request = generate_line(V5)
        self.assertEqual(request["styleCaption"], "落ち着いて")
        self.assertEqual(request["text"], "[shy]こんにちは")
        self.assertNotIn("caption", request)
        self.assertEqual(set(request["cfg"]), {"text", "speaker", "voice", "style", "tag"})

    def test_v41_line_reaches_the_worker_with_todays_request(self) -> None:
        request = generate_line(V41)
        self.assertEqual(request["caption"], "落ち着いて")
        self.assertEqual(request["text"], "こんにちは")
        self.assertNotIn("styleCaption", request)
        self.assertNotIn("cfg", request)
        self.assertEqual((request["textCfg"], request["voiceCfg"], request["captionCfg"]), (3.0, 5.0, 3.0))

    def test_line_style_and_tag_cfg_are_forwarded_only_to_a_tags_model(self) -> None:
        extra = {"styleCfg": 6.5, "tagCfg": 2.5}
        v5, v5_take = generate_line(V5, extra, with_take=True)
        self.assertEqual((v5["cfg"]["style"], v5["cfg"]["tag"]), (6.5, 2.5))
        self.assertEqual((v5_take["settings"]["styleCfg"], v5_take["settings"]["tagCfg"]), (6.5, 2.5))
        v41, v41_take = generate_line(V41, extra, with_take=True)
        self.assertNotIn("styleCfg", v41_take["settings"])
        self.assertNotIn("tagCfg", v41_take["settings"])
        self.assertNotIn("cfg", v41)
        self.assertNotIn("styleCfg", v41)
        self.assertNotIn("tagCfg", v41)

    def test_restored_take_uses_its_recorded_style_and_tag_cfg_not_new_project_settings(self) -> None:
        _, take = generate_line(V5, with_take=True, project_settings={"styleCfg": 2.0, "tagCfg": 3.5})
        self.assertEqual((take["settings"]["styleCfg"], take["settings"]["tagCfg"]), (2.0, 3.5))
        request, restored = generate_line(V5, with_take=True, project_settings={"styleCfg": 8.0, "tagCfg": 9.0}, restore_take=take)
        self.assertEqual((request["cfg"]["style"], request["cfg"]["tag"]), (2.0, 3.5))
        self.assertEqual((restored["settings"]["styleCfg"], restored["settings"]["tagCfg"]), (2.0, 3.5))

    def test_tags_model_records_project_then_capability_default_cfg(self) -> None:
        _, take = generate_line(V5, with_take=True, project_settings={"styleCfg": 4.0})
        self.assertEqual((take["settings"]["styleCfg"], take["settings"]["tagCfg"]), (4.0, 5.0))

    def test_v41_take_records_no_style_or_tag_cfg(self) -> None:
        _, take = generate_line(V41, with_take=True, project_settings={"styleCfg": 4.0, "tagCfg": 4.0})
        self.assertNotIn("styleCfg", take["settings"])
        self.assertNotIn("tagCfg", take["settings"])


class VoiceDesignCaptionRoleTests(unittest.TestCase):
    def _roles(self, capabilities: dict, *, kind: str, reference: bool) -> list[str | None]:
        capabilities = {"voiceDesign": True, "combinedReferenceCaption": True, **capabilities}
        roles: list[str | None] = []
        with TemporaryDirectory() as directory:
            root = Path(directory)
            ref = root / "baseline.wav"
            write_silence(ref)
            project = {"settings": {}, "characters": [], "candidates": [{"id": "base", "kind": "baseline", "file": str(ref)}] if reference else []}

            def synthesize(**kwargs):
                roles.append(kwargs.get("caption_role"))
                write_silence(kwargs["output"])
                return [kwargs["output"]]

            request = CandidateRequest(
                keywords="落ち着いた声", sample_text="こんにちは。", count=1, kind=kind,
                emotion="joy" if reference else None, reference_candidate_id="base" if reference else None,
            )
            with (
                patch("server.modules.constants.MEDIA_ROOT", root / "media"),
                patch("server.modules.tts_registry.selected_model_capabilities", return_value=capabilities),
                patch("server.modules.tts_registry.model_capabilities_for_selection", return_value=capabilities),
                patch("server.modules.project_repository.read_project", return_value=project),
                patch("server.modules.export_service.require_tts_available"),
                patch("server.modules.character_profiles.media_url", return_value="/api/media/candidates/x.wav"),
                patch("server.modules.project_repository.write_project"),
                patch("server.modules.inference.run_irodori", side_effect=synthesize),
                patch("server.modules.voice_reference.validate_voice_design_clip", return_value=1.0),
            ):
                character_routes.create_candidates(request)
        return roles

    def test_voice_role_only_without_reference_on_a_voice_and_style_model(self) -> None:
        self.assertEqual(self._roles(V5, kind="baseline", reference=False), ["voice"])

    def test_style_role_with_reference_or_on_other_models(self) -> None:
        self.assertEqual(self._roles(V5, kind="emotion", reference=True), ["style"])
        self.assertEqual(self._roles(V41, kind="baseline", reference=False), [None])


class ModelSwitchTests(unittest.TestCase):
    def test_model_switch_keeps_takes_and_selection(self) -> None:
        takes = [{"id": "t1", "audioUrl": "/media/a.wav", "seed": 1, "quality": "fast", "createdAt": 1}, {"id": "t2", "audioUrl": "/media/b.wav", "seed": 2, "quality": "fast", "createdAt": 2}]
        project = {
            "version": 1, "id": "p", "title": "T", "characters": [], "candidates": [],
            "settings": {"speechRate": 1.0, "steps": 40, "textCfg": 3.0, "voiceCfg": 5.0, "captionCfg": 3.0, "seed": 0, "quality": "quality", "llmBaseUrl": "x", "llmModel": "m"},
            "scenes": [{"id": "s", "title": "S", "lines": [{"id": "l", "characterId": "c", "text": "t", "stageDirection": "", "takes": takes, "selectedTakeId": "t2"}]}],
        }
        project_repository.write_project(copy.deepcopy(project))
        seen = []
        for repo in ("v41", "v5", "v41"):
            selection = {"model": {"repo": repo, "revision": "r"}}
            with patch("server.modules.tts_registry.effective_tts_selection", return_value=selection):
                loaded = project_repository.read_project()
            self.assertEqual(loaded["ttsSelection"], selection)
            line = loaded["scenes"][0]["lines"][0]
            seen.append((line["takes"], line["selectedTakeId"]))
        self.assertEqual(seen, [(takes, "t2")] * 3)


if __name__ == "__main__":
    unittest.main()
