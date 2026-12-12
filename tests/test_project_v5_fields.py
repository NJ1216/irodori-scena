from __future__ import annotations

import scena_test_isolation  # noqa: F401
import copy
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from server.app import app  # noqa: F401  (registers the backend dependencies)
from server.modules import project_patch_service
from server.modules.project_models import PersistedLine, PersistedSettings, StudioProjectModel


def legacy_project() -> dict:
    return {
        "version": 1,
        "revision": 4,
        "id": "project",
        "title": "Legacy",
        "characters": [],
        "candidates": [],
        "scenes": [{"id": "scene", "title": "S", "lines": [{"id": "line", "characterId": "c", "text": "t", "stageDirection": "", "takes": [], "selectedTakeId": "take", "captionCfg": 2.5}]}],
        "settings": {"speechRate": 1.0, "steps": 40, "textCfg": 3.0, "voiceCfg": 5.0, "captionCfg": 3.0, "seed": 1, "quality": "quality", "llmBaseUrl": "x", "llmModel": "m"},
    }


class ProjectV5FieldTests(unittest.TestCase):
    def setUp(self) -> None:
        self.project = legacy_project()

    def _write(self, project, **_kwargs):
        project["revision"] += 1
        self.project = project

    def _patch(self, kind, changes, line_id=None):
        with (
            patch("server.modules.project_repository.read_project", side_effect=lambda: self.project),
            patch("server.modules.project_repository.write_project", side_effect=self._write),
        ):
            return project_patch_service.apply_project_patch(kind, self.project["revision"], changes, line_id)

    def test_project_without_new_fields_loads_and_roundtrips_unchanged(self) -> None:
        original = legacy_project()
        loaded = StudioProjectModel.model_validate(copy.deepcopy(original))
        self.assertEqual(loaded.model_dump(exclude_unset=True), original)
        dumped = loaded.model_dump(exclude_none=True)
        for key in ("styleCfg", "tagCfg", "tagExpressions"):
            self.assertNotIn(key, dumped["settings"])
        self.assertNotIn("styleCfg", dumped["scenes"][0]["lines"][0])
        self.assertIsNone(loaded.settings.styleCfg)
        self.assertIsNone(loaded.scenes[0].lines[0].tagCfg)

    def test_patch_accepts_new_line_and_settings_fields(self) -> None:
        self._patch("settings", {"styleCfg": 4.0, "tagCfg": 2.0, "tagExpressions": True})
        self.assertEqual({k: self.project["settings"][k] for k in ("styleCfg", "tagCfg", "tagExpressions")}, {"styleCfg": 4.0, "tagCfg": 2.0, "tagExpressions": True})
        self._patch("line", {"styleCfg": 1.5, "tagCfg": 6.0}, "line")
        line = self.project["scenes"][0]["lines"][0]
        self.assertEqual((line["styleCfg"], line["tagCfg"]), (1.5, 6.0))
        StudioProjectModel.model_validate(self.project)

    def test_cfg_range_is_validated_like_caption_cfg(self) -> None:
        # captionCfg is a plain optional float: numbers pass, non-numbers fail.
        for model, base in ((PersistedLine, {"id": "l", "characterId": "c", "text": "t"}), (PersistedSettings, legacy_project()["settings"])):
            for field in ("captionCfg", "styleCfg", "tagCfg"):
                with self.subTest(model=model.__name__, field=field):
                    self.assertEqual(getattr(model.model_validate({**base, field: 12.5}), field), 12.5)
                    with self.assertRaises(ValidationError):
                        model.model_validate({**base, field: "loud"})
        with self.assertRaises(ValidationError):
            PersistedSettings.model_validate({**legacy_project()["settings"], "tagExpressions": "maybe"})

    def test_cfg_patch_keeps_selected_take(self) -> None:
        self._patch("line", {"styleCfg": 4.0}, "line")
        self._patch("line", {"tagCfg": 4.0}, "line")
        self.assertEqual(self.project["scenes"][0]["lines"][0]["selectedTakeId"], "take")

    def test_unknown_field_still_rejected(self) -> None:
        for kind, line_id in (("settings", None), ("line", "line")):
            with self.subTest(kind=kind), self.assertRaises(HTTPException) as raised:
                self._patch(kind, {"styleCfg": 1.0, "notAField": 1}, line_id)
            self.assertEqual(raised.exception.status_code, 422)
        self.assertNotIn("styleCfg", self.project["settings"])
        with self.assertRaises(HTTPException):
            self._patch("line", {"tagExpressions": True}, "line")


if __name__ == "__main__":
    unittest.main()
