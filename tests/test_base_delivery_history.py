from __future__ import annotations

import scena_test_isolation  # noqa: F401
from scena_test_isolation import patched_project_roots
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.app import app as _app  # noqa: F401  (registers the backend dependencies)
from server.modules import history, project_patch_service


class BaseDeliveryHistoryTests(unittest.TestCase):
    """One base delivery patch is exactly one history step, and undo restores the previous list."""

    def test_each_patch_is_one_step_and_undo_restores_the_previous_list(self) -> None:
        self.addCleanup(history.begin_history_session)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project_file = root / "project.json"
            media_root = root / "media"
            media_root.mkdir()
            project_file.write_text(json.dumps({"revision": 1, "scenes": [{"lines": [{"id": "line"}]}]}), encoding="utf-8")

            def read() -> dict:
                return json.loads(project_file.read_text(encoding="utf-8"))

            def write(project: dict, **_: object) -> None:
                project["revision"] += 1
                project_file.write_text(json.dumps(project), encoding="utf-8")

            def base() -> list[str] | None:
                return read()["scenes"][0]["lines"][0].get("baseDelivery")

            def choose(values: list[str]) -> None:
                before = history.capture_history_before("script")
                project_patch_service.apply_project_patch("line", read()["revision"], {"baseDelivery": values}, "line")
                history.commit_history("script", before)

            with (
                patched_project_roots(root, project_file, media_root),
                patch("server.modules.project_repository.read_project", side_effect=read),
                patch("server.modules.project_repository.write_project", side_effect=write),
            ):
                history.begin_history_session()
                choose(["calm, measured narration"])
                choose(["calm, measured narration", "deadpan"])
                choose([])
                self.assertIsNone(base())
                history.apply_history("script", "undo")
                self.assertEqual(base(), ["calm, measured narration", "deadpan"])
                history.apply_history("script", "undo")
                self.assertEqual(base(), ["calm, measured narration"])
                history.apply_history("script", "undo")
                self.assertIsNone(base())
                history.apply_history("script", "redo")
                self.assertEqual(base(), ["calm, measured narration"])


if __name__ == "__main__":
    unittest.main()
