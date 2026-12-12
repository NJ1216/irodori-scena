"""Shared helpers for the per-line pronunciation history suites."""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path

from server.app import app as _registered_app  # noqa: F401
from server.modules import history


class PronunciationHistoryCase(unittest.TestCase):
    def _change(self, project_file: Path, pronunciations: list[dict[str, str]]) -> None:
        before = history.capture_history_before("script")
        self._write(project_file, pronunciations)
        history.commit_history("script", before)

    @staticmethod
    def _write(project_file: Path, pronunciations: list[dict[str, str]]) -> None:
        project_file.write_text(
            json.dumps({"scenes": [{"lines": [{"pronunciations": pronunciations}]}]}), encoding="utf-8"
        )

    @staticmethod
    def _read(project_file: Path) -> list[dict[str, str]]:
        return json.loads(project_file.read_text(encoding="utf-8"))["scenes"][0]["lines"][0]["pronunciations"]
