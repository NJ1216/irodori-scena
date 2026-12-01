from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import server.app as app_module
from server.modules import (
    export_service,
    llm_model_tests,
    lora_preview,
    lora_resource_guard,
    model_runtime_jobs,
    mtp_assets,
    rhubarb_runtime,
    tts_downloads,
)


class UpdateReadinessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app_module.app)

    def readiness(self) -> dict:
        response = self.client.get("/api/app/update-readiness")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def assert_busy(self, token: str) -> None:
        self.assertEqual(self.readiness(), {"ready": False, "reasons": [token]})

    def test_idle_is_ready(self) -> None:
        self.assertEqual(self.readiness(), {"ready": True, "reasons": []})

    def test_draft_job_blocks(self) -> None:
        with patch.object(export_service, "active_draft_job", return_value=True):
            self.assert_busy("draft")

    def test_export_job_blocks(self) -> None:
        with patch.object(export_service, "active_export_job", return_value=True):
            self.assert_busy("export")

    def test_held_synthesis_lock_blocks(self) -> None:
        with app_module.deps.INFERENCE_SYNTHESIS_LOCK:
            self.assert_busy("synthesis")

    def test_auto_render_blocks(self) -> None:
        with patch.dict(app_module.deps.AUTO_RENDER_ACTIVE, {"lineId": "line_1"}):
            self.assert_busy("synthesis")

    def test_model_runtime_job_blocks(self) -> None:
        with patch.dict(model_runtime_jobs.JOBS, {"j": {"state": "downloading"}}, clear=True):
            self.assert_busy("model-runtime")

    def test_lora_training_blocks(self) -> None:
        with patch.object(lora_resource_guard, "_JOB_ID", "job_1"):
            self.assert_busy("lora")

    def test_lora_preview_blocks(self) -> None:
        with patch.dict(lora_preview.JOBS, {"a": {"status": "generating"}}, clear=True):
            self.assert_busy("lora")

    def test_tts_install_blocks(self) -> None:
        with patch.dict(tts_downloads.TTS_JOBS, {"t": {"state": "running"}}, clear=True):
            self.assert_busy("tts-install")

    def test_mtp_download_blocks(self) -> None:
        with patch.dict(mtp_assets.JOBS, {"m": {"state": "downloading"}}, clear=True):
            self.assert_busy("tts-install")

    def test_rhubarb_install_blocks(self) -> None:
        with patch.object(rhubarb_runtime, "INSTALL_JOB", {"state": "downloading"}):
            self.assert_busy("rhubarb")

    def test_script_assistant_job_blocks(self) -> None:
        with patch.dict(app_module.deps.SCRIPT_ASSISTANT_JOBS, {"s": {"status": "generating"}}, clear=True):
            self.assert_busy("script-assistant")

    def test_profile_suggestion_job_blocks(self) -> None:
        with patch.dict(app_module.deps.PROFILE_SUGGESTION_JOBS, {"p": {"status": "generating"}}, clear=True):
            self.assert_busy("profile-suggestion")

    def test_local_llm_processing_blocks(self) -> None:
        with patch("server.modules.llm_runtime_binding.local_processing", return_value=True):
            self.assert_busy("local-llm")

    def test_llm_model_test_blocks(self) -> None:
        with patch.dict(llm_model_tests.MODEL_TESTS, {"c": {"state": "running", "cardId": "x"}}, clear=True):
            self.assert_busy("llm-model-test")

    def test_reports_multiple_reasons(self) -> None:
        with patch.object(export_service, "active_export_job", return_value=True), \
                patch.object(rhubarb_runtime, "INSTALL_JOB", {"state": "queued"}):
            self.assertEqual(self.readiness(), {"ready": False, "reasons": ["export", "rhubarb"]})


if __name__ == "__main__":
    unittest.main()
