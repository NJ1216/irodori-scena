from __future__ import annotations

import scena_test_isolation  # noqa: F401
import hashlib
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch


import server.app as app_module
from server.modules import tts_registry as tts_registry_module
from tts_registry_case import TtsRegistryTestCase


class TtsRegistrySelectionTests(TtsRegistryTestCase):
    def test_engine_scan_skips_venv_and_discovers_standard_huggingface_cache(self) -> None:
        root, engine, _, _ = self._external_library_fixture()
        for index in range(2600):
            (engine / f".venv/lib/package-{index}").mkdir(parents=True)
        hf_home = self.root / "huggingface"
        model = hf_home / "hub/models--Aratako--Irodori-TTS-v4.1-Small/snapshots/revision"
        legacy_model = hf_home / "hub/models--Aratako--Irodori-TTS-500M-v3/snapshots/revision"
        unsupported_v2_model = hf_home / "hub/models--Aratako--Irodori-TTS-500M-v2/snapshots/revision"
        legacy_tokenizer = hf_home / "hub/models--llm-jp--llm-jp-3-150m/snapshots/revision"
        codec = hf_home / "hub/models--Aratako--Semantic-DACVAE-Japanese-32dim/snapshots/revision"
        (model / "tokenizer").mkdir(parents=True)
        legacy_model.mkdir(parents=True)
        unsupported_v2_model.mkdir(parents=True)
        legacy_tokenizer.mkdir(parents=True)
        codec.mkdir(parents=True)
        (model / "model.safetensors").write_bytes(b"cached-model")
        (legacy_model / "model.safetensors").write_bytes(b"legacy-model")
        (unsupported_v2_model / "model.safetensors").write_bytes(b"unsupported-v2-model")
        (legacy_tokenizer / "tokenizer.json").write_text("{}", encoding="utf-8")
        (codec / "weights.pth").write_bytes(b"cached-codec")
        with patch.dict(os.environ, {"HF_HOME": str(hf_home)}):
            scan = self.client.post("/api/tts/libraries/scan", json={"path": str(root)}).json()
            self.assertFalse(scan["limited"])
            cached_models = [item for item in scan["models"] if "huggingface" in item["path"]]
            self.assertEqual({Path(item["path"]).resolve() for item in cached_models}, {model.resolve(), legacy_model.resolve()})
            modern_candidate = next(item for item in cached_models if Path(item["path"]).resolve() == model.resolve())
            self.assertEqual(modern_candidate["displayName"], "Irodori-TTS v4.1 Small")
            self.assertEqual(modern_candidate["repo"], "Aratako/Irodori-TTS-v4.1-Small")
            self.assertEqual(modern_candidate["revision"], "revision")
            legacy_candidate = next(item for item in cached_models if Path(item["path"]).resolve() == legacy_model.resolve())
            self.assertEqual(legacy_candidate["displayName"], "Irodori-TTS v3 Base")
            self.assertEqual(Path(legacy_candidate["tokenizerPath"]).resolve(), legacy_tokenizer.resolve())
            self.assertEqual([Path(item["path"]).resolve() for item in scan["codecs"] if "huggingface" in item["path"]], [codec.resolve()])
            registry = self.client.post("/api/tts/libraries", json={"root": str(root), "engine_path": str(engine)}).json()
            library_id = registry["libraries"][0]["id"]
            catalog = app_module.tts_catalog()
            catalog["models"][0]["modelSha256"] = hashlib.sha256(b"cached-model").hexdigest()
            catalog["models"][0]["codecSha256"] = hashlib.sha256(b"cached-codec").hexdigest()
            with patch.object(tts_registry_module, "tts_catalog", return_value=catalog):
                job = self.client.post(f"/api/tts/libraries/{library_id}/models", json={"model_path": str(model), "codec_path": str(codec)}).json()
                for _ in range(100):
                    job = self.client.get(f"/api/tts/library-model-jobs/{job['id']}").json()
                    if job["state"] not in {"queued", "running", "cancelling"}:
                        break
                    time.sleep(0.01)
            self.assertEqual(job["state"], "complete")




if __name__ == "__main__":
    unittest.main()
