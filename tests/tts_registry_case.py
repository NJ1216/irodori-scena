from __future__ import annotations

import scena_test_isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import keyring
from fastapi.testclient import TestClient

import server.app as app_module
from server.modules import constants


class TtsRegistryTestCase(unittest.TestCase):
    """Registry fixtures: a throwaway data root, dummy assets, and a TestClient."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.patches = [
            # Registry fixtures use dummy assets/Popen; a preparation thread
            # must never outlive those patches and consume a sibling's mock.
            patch("server.modules.tts_runtime.start_tts_prepare", return_value={}),
            patch.dict(os.environ, {"HF_HOME": str(self.root / "empty-huggingface")}),
            patch.object(keyring, "get_password", return_value=None),
            patch.object(constants, "DATA_ROOT", self.root),
            patch.object(constants, "APP_STATE_FILE", self.root / "app-state.json"),
            patch.object(constants, "TTS_ASSETS_ROOT", self.root / "tts"),
            patch.object(constants, "TTS_ENGINES_ROOT", self.root / "tts/engines"),
            patch.object(constants, "TTS_ENVIRONMENTS_ROOT", self.root / "tts/environments"),
            patch.object(constants, "TTS_MODELS_ROOT", self.root / "tts/models"),
            patch.object(constants, "TTS_CODECS_ROOT", self.root / "tts/codecs"),
            patch.object(constants, "TTS_DOWNLOADS_ROOT", self.root / "tts/downloads"),
            patch.object(constants, "TTS_REGISTRY_FILE", self.root / "tts/registry.json"),
            patch.object(constants, "PROJECT_FILE", self.root / "project.json"),
            patch.object(constants, "MEDIA_ROOT", self.root / "media"),
            patch.object(constants, "ACTIVE_PROJECT_ROOT", self.root),
            patch.object(constants, "ACTIVE_PROJECT_PATH", None),
            patch.object(constants, "CONNECTION_SETTINGS_FILE", self.root / "connection-settings.json"),
        ]
        for item in self.patches:
            item.start()
        app_module.ensure_data_root()
        app_module.ensure_tts_storage()
        self.client = TestClient(app_module.app)

    def tearDown(self) -> None:
        for item in reversed(self.patches):
            item.stop()
        self.temporary.cleanup()

    def _external_library_fixture(self) -> tuple[Path, Path, Path, Path]:
        root = self.root / "existing-library"
        engine = root / "checkout"
        model = root / "nested/models/standard"
        codec = root / "shared/codec"
        (engine / "irodori_tts").mkdir(parents=True)
        (engine / ".venv/bin").mkdir(parents=True)
        (model / "tokenizer").mkdir(parents=True)
        codec.mkdir(parents=True)
        (engine / "infer.py").write_text("", encoding="utf-8")
        python = engine / ".venv/bin/python"
        python.write_text("#!/bin/sh\n", encoding="utf-8")
        python.chmod(0o755)
        (model / "model.safetensors").write_bytes(b"known-model")
        (codec / "weights.pth").write_bytes(b"known-codec")
        return root, engine, model, codec
