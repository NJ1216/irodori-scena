from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from server import app as _app  # noqa: F401
from server.modules import tts_runtime


class TtsWorkerReleaseTests(unittest.TestCase):
    def setUp(self):
        self.status = dict(tts_runtime._STATUS)
        self.epoch = tts_runtime._EPOCH
        self.stops: list[str] = []
        self.addCleanup(self._restore)
        selected = patch.object(tts_runtime, "_selected_model_id", return_value="selected")
        selected.start()
        self.addCleanup(selected.stop)
        stop = patch("server.modules.inference.shutdown_inference_worker", side_effect=lambda: self.stops.append("stop"))
        stop.start()
        self.addCleanup(stop.stop)

    def _restore(self):
        tts_runtime._STATUS.clear()
        tts_runtime._STATUS.update(self.status)
        tts_runtime._EPOCH = self.epoch

    def _ready(self):
        tts_runtime._set(state="ready", modelId="selected", stage="ready", message="準備完了", releaseReason=None)

    def test_release_stops_worker_and_reports_stopped(self):
        self._ready()
        tts_runtime.release_tts_worker("model-changed")
        status = tts_runtime.tts_runtime_status()
        self.assertEqual(self.stops, ["stop"])
        self.assertEqual((status["state"], status["releaseReason"], status["modelId"]), ("stopped", "model-changed", "selected"))

    def test_llm_release_keeps_its_message(self):
        self._ready()
        tts_runtime.release_tts_worker("SCENA内蔵LLMの安全余裕を確保", message="LLM用に解放")
        self.assertEqual(tts_runtime.tts_runtime_status()["message"], "LLM用に解放")

    def test_preload_released_while_loading_does_not_publish_ready(self):
        def load_then_get_released(**_kwargs):
            tts_runtime.release_tts_worker("model-changed")

        with patch.object(tts_runtime, "_post_draft_policy", return_value=(True, True, "unified-memory-policy")), patch.object(
            tts_runtime, "deps", SimpleNamespace(
                active_draft_job=lambda: False, active_export_job=lambda: False,
                memory_ownership=lambda: {"owner": None},
                prepare_irodori_worker=load_then_get_released,
                shutdown_inference_worker=lambda: self.stops.append("stop"),
                start_cuda_calibration=lambda *_args: self.fail("calibration started for a released worker"),
            ),
        ), patch.object(tts_runtime.threading, "Thread") as thread:
            tts_runtime.start_tts_prepare(startup=True)
            thread.call_args.kwargs["target"](*thread.call_args.kwargs["args"])
        self.assertEqual(tts_runtime.tts_runtime_status()["state"], "stopped")

    def test_every_worker_stop_for_a_reason_goes_through_release(self):
        from server.modules import llm_model_tests, lora_resource_guard, resource_coordinator, tts_registry

        for module in (resource_coordinator, tts_registry, lora_resource_guard, llm_model_tests):
            with self.subTest(module=module.__name__), open(module.__file__, encoding="utf-8") as source:
                text = source.read()
                self.assertNotIn("shutdown_inference_worker()", text)
                self.assertIn("release_tts_worker(", text)


if __name__ == "__main__":
    unittest.main()
