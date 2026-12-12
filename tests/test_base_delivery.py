from __future__ import annotations

import scena_test_isolation  # noqa: F401
import copy
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from server.app import app  # noqa: F401  (registers the backend dependencies)
from server.modules import export_service, line_insertion, project_patch_service
from server.modules.base_delivery import base_delivery_tag, copied_base_delivery, drop_empty_base_delivery, validated_base_delivery, with_base_delivery
from server.modules.export_bundle import ExportLine, subtitle_export_text
from server.modules.line_split import InsertLineRequest, split_dialogue_line
from server.modules.project_models import PersistedLine, StudioProjectModel
from server.modules.project_routes import _script_text
from test_v5_line_generation import V5, V41, generate_line

BASE = ["calm, measured narration", "deadpan"]


class SendPathTests(unittest.TestCase):
    def test_v5_prefixes_the_base_delivery_before_the_text(self) -> None:
        request = generate_line(V5, {"text": "こんにちは", "baseDelivery": BASE})
        self.assertEqual(request["text"], "[calm, measured narration, deadpan]こんにちは")

    def test_v5_base_comes_before_existing_inline_tags(self) -> None:
        request = generate_line(V5, {"text": "😊[angry]やあ", "baseDelivery": ["calm"]})
        self.assertEqual(request["text"], "[calm][angry]やあ")

    def test_v41_request_is_identical_with_or_without_a_base(self) -> None:
        plain, _ = generate_line(V41, with_take=True)
        based, take = generate_line(V41, {"baseDelivery": BASE}, with_take=True)
        def scrub(request: dict) -> str:
            return json.dumps({key: value for key, value in request.items() if key not in ("output", "refWav")}, sort_keys=True, default=str)

        self.assertEqual(scrub(based), scrub(plain))
        self.assertNotIn("baseDelivery", take)

    def test_v5_without_base_is_unchanged(self) -> None:
        request, take = generate_line(V5, with_take=True)
        self.assertEqual(request["text"], "[shy]こんにちは")
        self.assertNotIn("baseDelivery", take)

    def test_stored_text_and_rendered_text_never_carry_the_tag(self) -> None:
        request, take = generate_line(V5, {"text": "こんにちは", "baseDelivery": BASE}, with_take=True)
        self.assertTrue(request["text"].startswith("[calm"))
        self.assertEqual(take["renderedText"], "こんにちは")
        self.assertEqual(take["baseDelivery"], BASE)

    def test_restore_sends_the_take_base_not_the_line_base(self) -> None:
        _, take = generate_line(V5, {"baseDelivery": ["deadpan"]}, with_take=True)
        request = generate_line(V5, {"baseDelivery": ["calm"]}, restore_take=take)
        self.assertEqual(request["text"], "[deadpan][shy]こんにちは")

    def test_restoring_an_old_take_without_the_key_sends_no_prefix(self) -> None:
        _, take = generate_line(V5, with_take=True)
        self.assertNotIn("baseDelivery", take)
        request = generate_line(V5, {"baseDelivery": ["calm"]}, restore_take=take)
        self.assertEqual(request["text"], "[shy]こんにちは")

    def test_invalid_stored_values_send_no_prefix_and_do_not_raise(self) -> None:
        for stored in (["ソフト"], "calm", [3], ["a", "a"], []):
            with self.subTest(stored=stored):
                request, take = generate_line(V5, {"baseDelivery": stored}, with_take=True)
                self.assertEqual(request["text"], "[shy]こんにちは")
                self.assertNotIn("baseDelivery", take)


class ValidationTests(unittest.TestCase):
    def test_validated_base_delivery(self) -> None:
        self.assertIsNone(validated_base_delivery(None))
        self.assertIsNone(validated_base_delivery([]))
        self.assertEqual(validated_base_delivery([" calm ", "deadpan"]), ["calm", "deadpan"])
        for bad in (["ソフト"], ["a", "a"], ["a" * 40, "b" * 40], "calm", [1], [""], {"a": 1}):
            with self.subTest(bad=bad), self.assertRaises(HTTPException) as raised:
                validated_base_delivery(bad)
            self.assertEqual(raised.exception.status_code, 422)

    def test_tag_helpers(self) -> None:
        self.assertEqual(base_delivery_tag(["ab", "bc"]), "[ab, bc]")
        self.assertIsNone(base_delivery_tag(None))
        self.assertEqual(with_base_delivery("x", ["ab"], "emoji"), "x")
        self.assertEqual(with_base_delivery("x", ["ab"], "tags"), "[ab]x")


class StoredValueTests(unittest.TestCase):
    def test_a_project_with_a_malformed_stored_base_still_loads_unchanged(self) -> None:
        for stored in ("calm", [3], ["ソフト"], [], ["a" * 81]):
            with self.subTest(stored=stored):
                line = {"id": "l", "characterId": "c", "text": "t", "baseDelivery": stored, "takes": [{"id": "t1", "audioUrl": "a", "seed": 1, "quality": "fast", "createdAt": 1, "baseDelivery": stored}]}
                dumped = PersistedLine.model_validate(line).model_dump(exclude_none=True)
                self.assertEqual(dumped["baseDelivery"], stored)
                self.assertEqual(dumped["takes"][0]["baseDelivery"], stored)

    def test_a_full_save_never_stores_an_empty_base(self) -> None:
        project = {"scenes": [{"lines": [{"id": "a", "baseDelivery": []}, {"id": "b", "baseDelivery": ["calm"]}, {"id": "c"}]}]}
        drop_empty_base_delivery(project)
        lines = project["scenes"][0]["lines"]
        self.assertNotIn("baseDelivery", lines[0])
        self.assertEqual(lines[1]["baseDelivery"], ["calm"])

    def test_a_take_stores_the_cleaned_list_that_was_sent(self) -> None:
        _, take = generate_line(V5, {"baseDelivery": [" calm "]}, with_take=True)
        self.assertEqual(take["baseDelivery"], ["calm"])


class PatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = {
            "version": 1, "revision": 4, "title": "T", "characters": [], "settings": {},
            "scenes": [{"id": "scene", "lines": [{"id": "line", "characterId": "c", "text": "t", "selectedTakeId": "take"}]}],
        }

    def _write(self, project, **_kwargs) -> None:
        project["revision"] += 1
        self.project = project

    def _patch(self, changes):
        with (
            patch("server.modules.project_repository.read_project", side_effect=lambda: self.project),
            patch("server.modules.project_repository.write_project", side_effect=self._write),
        ):
            return project_patch_service.apply_project_patch("line", self.project["revision"], changes, "line")

    @property
    def line(self) -> dict:
        return self.project["scenes"][0]["lines"][0]

    def test_valid_list_is_stored_and_clears_the_selected_take(self) -> None:
        self._patch({"baseDelivery": [" calm "]})
        self.assertEqual(self.line["baseDelivery"], ["calm"])
        self.assertIsNone(self.line["selectedTakeId"])

    def test_empty_list_or_null_removes_the_key(self) -> None:
        for cleared in ([], None):
            with self.subTest(cleared=cleared):
                self._patch({"baseDelivery": ["calm"]})
                self._patch({"baseDelivery": cleared})
                self.assertNotIn("baseDelivery", self.line)

    def test_invalid_values_answer_422_and_leave_the_line_unchanged(self) -> None:
        for bad in (["ソフト"], ["a", "a"], ["a" * 40, "b" * 40]):
            with self.subTest(bad=bad):
                before = copy.deepcopy(self.project)
                with self.assertRaises(HTTPException) as raised:
                    self._patch({"baseDelivery": bad})
                self.assertEqual(raised.exception.status_code, 422)
                self.assertEqual(self.project, before)

    def test_v41_project_file_roundtrips_without_the_field(self) -> None:
        original = {
            "version": 1, "revision": 1, "id": "p", "title": "T", "characters": [], "candidates": [],
            "scenes": [{"id": "s", "title": "S", "lines": [{"id": "l", "characterId": "c", "text": "t", "stageDirection": "", "takes": [], "selectedTakeId": None}]}],
            "settings": {"speechRate": 1.0, "steps": 40, "textCfg": 3.0, "voiceCfg": 5.0, "captionCfg": 3.0, "seed": 1, "quality": "quality", "llmBaseUrl": "x", "llmModel": "m"},
        }
        loaded = StudioProjectModel.model_validate(copy.deepcopy(original))
        self.assertEqual(loaded.model_dump(exclude_unset=True), original)
        self.assertNotIn("baseDelivery", loaded.model_dump(exclude_none=True)["scenes"][0]["lines"][0])


class CopyRuleTests(unittest.TestCase):
    def test_copied_base_delivery_rules(self) -> None:
        lines = [{"characterId": "a", "baseDelivery": ["calm"]}, {"characterId": "b"}]
        copied = copied_base_delivery(lines, 2, "a")
        self.assertEqual(copied, ["calm"])
        self.assertIsNot(copied, lines[0]["baseDelivery"])
        self.assertIsNone(copied_base_delivery(lines, 2, "b"))
        self.assertIsNone(copied_base_delivery(lines, 0, "a"))
        self.assertIsNone(copied_base_delivery(lines, 2, "z"))

    def _insert(self, project: dict, **request):
        with (
            patch("server.modules.project_repository.read_project", return_value=project),
            patch("server.modules.project_repository.write_project"),
        ):
            return line_insertion._insert_line_locked("s2", InsertLineRequest(**request))

    def _project(self) -> dict:
        return {
            "characters": [{"id": "a"}, {"id": "b"}],
            "scenes": [
                {"id": "s1", "lines": [{"id": "old", "characterId": "a", "text": "x", "baseDelivery": ["whisper"]}]},
                {"id": "s2", "lines": [
                    {"id": "l1", "characterId": "a", "text": "x", "baseDelivery": ["calm"]},
                    {"id": "l2", "characterId": "b", "text": "y"},
                    {"id": "l3", "characterId": "a", "text": "z"},
                ]},
            ],
        }

    def test_insert_below_copies_from_the_same_speaker_without_linking(self) -> None:
        project = self._project()
        project["scenes"][1]["lines"].pop()  # l1(a, calm), l2(b); insert before the end -> neighbour is l2 (b)
        project["scenes"][1]["lines"][1]["characterId"] = "a"
        project["scenes"][1]["lines"][1].pop("baseDelivery", None)
        project["scenes"][1]["lines"][0]["baseDelivery"] = ["calm"]
        # Insert before l2 (speaker a): nearest earlier a-line is l1.
        saved = self._insert(project, before_line_id="l2")
        created = saved["scenes"][1]["lines"][1]
        self.assertEqual(created["baseDelivery"], ["calm"])
        project["scenes"][1]["lines"][0]["baseDelivery"].append("later")
        self.assertEqual(created["baseDelivery"], ["calm"])

    def test_another_speaker_in_between_is_skipped_and_nothing_means_absent(self) -> None:
        project = self._project()
        saved = self._insert(project, before_line_id="l3")  # neighbour l3 is a; l2 (b) skipped -> l1
        self.assertEqual(saved["scenes"][1]["lines"][2]["baseDelivery"], ["calm"])
        project = self._project()
        project["scenes"][1]["lines"][0].pop("baseDelivery")
        saved = self._insert(project, before_line_id="l3")
        self.assertNotIn("baseDelivery", saved["scenes"][1]["lines"][2])

    def test_earlier_scene_is_not_consulted(self) -> None:
        project = self._project()
        project["scenes"][1]["lines"] = [{"id": "only", "characterId": "a", "text": "x"}]
        saved = self._insert(project, before_line_id="only")
        self.assertNotIn("baseDelivery", saved["scenes"][1]["lines"][0])

    def test_add_cue_member_copies_for_the_chosen_cast(self) -> None:
        project = self._project()
        lines = project["scenes"][1]["lines"]
        lines.insert(0, {"id": "l0", "characterId": "b", "text": "w", "baseDelivery": ["deadpan"]})
        request = type("R", (), {"character_id": "b"})()
        with (
            patch("server.modules.project_repository.read_project", return_value=project),
            patch("server.modules.project_repository.write_project"),
        ):
            saved = line_insertion._add_cue_member_locked("s2", "l1", request)
        members = saved["scenes"][1]["lines"]
        self.assertEqual(members[2]["baseDelivery"], ["deadpan"])
        self.assertEqual(members[2]["characterId"], "b")

    def test_split_keeps_the_base_on_both_halves_including_at_the_end(self) -> None:
        for offset in (1, 2):
            with self.subTest(offset=offset):
                scene = {"lines": [{"id": "src", "characterId": "a", "text": "ab", "baseDelivery": ["calm"], "takes": []}]}
                created = split_dialogue_line(scene, "src", offset, "new")
                self.assertEqual(created["baseDelivery"], ["calm"])
                self.assertEqual(scene["lines"][0]["baseDelivery"], ["calm"])
                self.assertIsNot(created["baseDelivery"], scene["lines"][0]["baseDelivery"])


class SignatureAndLeakTests(unittest.TestCase):
    def _signature(self, capabilities: dict, line: dict) -> str:
        project = {"settings": {}, "characters": [], "ttsSelection": {}}
        with patch("server.modules.tts_registry.model_capabilities_for_selection", return_value=capabilities):
            return export_service.line_render_signature(project, {"id": "l", "characterId": "c", "text": "t", **line})

    def test_signature_changes_only_on_tags_models_with_a_base(self) -> None:
        self.assertEqual(self._signature(V41, {}), self._signature(V41, {"baseDelivery": BASE}))
        self.assertEqual(self._signature(V5, {}), self._signature(V5, {"baseDelivery": ["ソフト"]}))
        self.assertNotEqual(self._signature(V5, {}), self._signature(V5, {"baseDelivery": BASE}))
        self.assertNotIn("baseDelivery", self._signature(V41, {"baseDelivery": BASE}))

    def test_exports_and_scripts_never_contain_the_base(self) -> None:
        line = {"id": "l", "characterId": "c", "text": "こんにちは", "baseDelivery": BASE, "stageDirection": ""}
        for include_emoji in (True, False):
            item = ExportLine(0, {}, line, "c", "こんにちは", "b")
            self.assertNotIn("measured narration", subtitle_export_text(item, include_emoji))
        project = {"characters": [{"id": "c", "name": "C"}], "scenes": [{"id": "s", "title": "S", "lines": [line]}]}
        self.assertNotIn("measured narration", _script_text(project))
        scene = {"lines": [dict(line, takes=[])]}
        created = split_dialogue_line(scene, "l", 2, "n")
        self.assertNotIn("measured narration", created["text"] + scene["lines"][0]["text"])


class FileSizeTests(unittest.TestCase):
    def test_script_routes_stays_under_the_line_limit(self) -> None:
        from pathlib import Path

        path = Path(__file__).resolve().parents[1] / "server" / "modules" / "script_routes.py"
        self.assertLessEqual(len(path.read_text(encoding="utf-8").splitlines()), 494)


if __name__ == "__main__":
    unittest.main()
