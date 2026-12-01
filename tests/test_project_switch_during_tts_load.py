from __future__ import annotations

import scena_test_isolation  # noqa: F401
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from server.app import app as _registered_app  # noqa: F401
from server.modules import project_routes
from server.modules.llm_runtime_binding import LOCK as RUNTIME_LOCK
from server.registry import deps

# The startup preload holds the worker lock for the whole model load on every
# platform, and the runtime lock as well on Windows (inference.prepare_irodori_worker).
SWITCH_DEADLINE_SECONDS = 2.0


class _PreloadHoldingLocks:
    def __enter__(self) -> "_PreloadHoldingLocks":
        self._held, self._release = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._hold, daemon=True)
        self._thread.start()
        if not self._held.wait(5):
            raise RuntimeError("preload stand-in did not take the locks")
        return self

    def _hold(self) -> None:
        with RUNTIME_LOCK, deps.INFERENCE_WORKER_LOCK:
            self._held.set()
            self._release.wait(30)

    def __exit__(self, *_exc: object) -> None:
        self._release.set()
        self._thread.join(5)


def _finishes(action) -> tuple[bool, list[BaseException]]:
    errors: list[BaseException] = []

    def run() -> None:
        try:
            action()
        except BaseException as error:  # noqa: BLE001 - reported to the test
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(SWITCH_DEADLINE_SECONDS)
    return not thread.is_alive(), errors


class ProjectSwitchDuringTtsLoadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(project_routes, "_prepare_tts_when_eager"))
        self.stack.enter_context(patch.object(project_routes, "_require_workspace_switch_available"))

    def _patch_open(self, root: Path) -> None:
        selected = root / "opened.scena"
        selected.write_bytes(b"container")
        project = {"id": "project", "characters": [], "scenes": []}

        def extract(_selected, target):
            target.mkdir(parents=True)
            (target / "project.json").write_text("{}", encoding="utf-8")

        for target, kwargs in (
            ("server.modules.project_container.container_signature", {"return_value": {}}),
            ("server.modules.project_container.container_requires_upgrade", {"return_value": False}),
            ("server.modules.project_container.working_root", {"return_value": root / "workspace"}),
            ("server.modules.project_container.extract_container", {"side_effect": extract}),
            ("server.modules.project_models.StudioProjectModel.model_validate", {}),
            ("server.modules.workspace.activate_project_container", {}),
            ("server.modules.workspace.ensure_data_root", {}),
            ("server.modules.history.begin_history_session", {}),
            ("server.modules.project_repository.read_project", {"return_value": project}),
            ("server.modules.project_pronunciation_snapshot.reconcile_script_pronunciations", {"return_value": False}),
            ("server.modules.media_integrity.reconcile_project_media", {"return_value": 0}),
            ("server.modules.project_cache_cleanup.cleanup_loaded_project", {}),
            ("server.modules.cast_sync.global_cast_update_candidates", {"return_value": []}),
            ("server.modules.derived_audio_preparation.reset_overlap_preparation", {}),
        ):
            self.stack.enter_context(patch(target, **kwargs))
        self.stack.enter_context(patch.object(project_routes, "_selected_project_file", return_value=selected))

    def test_open_workspace_returns_while_preload_holds_runtime_locks(self) -> None:
        with TemporaryDirectory() as directory:
            self._patch_open(Path(directory))
            with _PreloadHoldingLocks():
                finished, errors = _finishes(project_routes.open_workspace)
        self.assertTrue(finished, "opening a project waited for the model preload")
        self.assertEqual(errors, [])

    def test_new_project_returns_while_preload_holds_runtime_locks(self) -> None:
        with _PreloadHoldingLocks():
            finished, errors = _finishes(project_routes.create_new_project)
        self.assertTrue(finished, "creating a project waited for the model preload")
        self.assertEqual(errors, [])

    def test_project_switch_keeps_the_loaded_worker(self) -> None:
        self.stack.enter_context(
            patch("server.modules.inference.shutdown_inference_worker", side_effect=AssertionError("worker stopped"))
        )
        with TemporaryDirectory() as directory:
            self._patch_open(Path(directory))
            project_routes.open_workspace()
        project_routes.create_new_project()


if __name__ == "__main__":
    unittest.main()
