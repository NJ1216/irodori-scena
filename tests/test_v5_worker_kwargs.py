from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from server import app as _app  # noqa: F401
from server.modules import inference
from server.modules.tts_catalog import capability_fields

V5 = {**capability_fields("v5", True), "supportsRuntimeCfg": True}
V41 = {**capability_fields("v41", True), "supportsRuntimeCfg": True}
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))


def request(**overrides):
    base = {
        "operation": "synthesize", "text": "本文", "styleCaption": "静かに", "voiceCaption": None, "output": "o.wav",
        "seed": 7, "refWav": "ref.wav", "steps": 12, "durationScale": 0.8, "seconds": None, "numCandidates": 2,
        "loraAdapter": None, "cfg": {"text": 3.0, "speaker": 5.0, "voice": 3.0, "style": 5.0, "tag": 5.0},
        "schedule": "sway",
    }
    return {**base, **overrides}


class CalibrateWithoutCandidatesTests(unittest.TestCase):
    def test_calibrate_is_not_run_and_loads_no_model_while_cuda_has_no_candidate(self) -> None:
        import irodori_v5_acceleration
        import irodori_v5_worker

        with patch.dict(irodori_v5_acceleration.PROMOTED, {"cuda": frozenset()}), \
                patch.object(irodori_v5_worker, "_runtime", side_effect=AssertionError("model loaded")):
            outputs, execution = irodori_v5_worker.synthesize(request(operation="calibrate", referenceProbe=True))
        self.assertEqual(outputs, [])
        self.assertEqual((execution["optimizationProfile"], execution["fallbackReason"]), ("not-run", "calibration-not-needed"))


class BuildSamplingKwargsTests(unittest.TestCase):
    def kwargs(self, **overrides):
        import irodori_v5_worker
        return irodori_v5_worker.build_sampling_kwargs(request(**overrides))

    def test_worker_imports_without_torch(self) -> None:
        import irodori_v5_worker
        self.assertNotIn("torch", irodori_v5_worker.__dict__)

    def test_worker_ignores_sigusr1(self) -> None:
        import signal
        import irodori_v5_worker  # noqa: F401
        if hasattr(signal, "SIGUSR1"):
            self.assertEqual(signal.getsignal(signal.SIGUSR1), signal.SIG_IGN)

    def test_kwargs_map_all_five_scales(self) -> None:
        kwargs = self.kwargs(cfg={"text": 1.0, "speaker": 2.0, "voice": 3.0, "style": 4.0, "tag": 6.0})
        self.assertEqual(
            (kwargs["cfg_scale_text"], kwargs["cfg_scale_speaker"], kwargs["cfg_scale_voice"],
             kwargs["cfg_scale_style"], kwargs["cfg_scale_tag"]),
            (1.0, 2.0, 3.0, 4.0, 6.0),
        )
        self.assertEqual(kwargs["t_schedule_mode"], "sway")
        self.assertEqual((kwargs["num_steps"], kwargs["num_candidates"], kwargs["seed"]), (12, 2, 7))
        self.assertEqual(kwargs["ref_wav"], "ref.wav")

    def test_empty_captions_become_none(self) -> None:
        kwargs = self.kwargs(styleCaption="  ", voiceCaption="", refWav="")
        self.assertIsNone(kwargs["style_caption"])
        self.assertIsNone(kwargs["voice_caption"])
        self.assertIsNone(kwargs["ref_wav"])
        self.assertEqual(self.kwargs(styleCaption=None, voiceCaption="低い声", refWav=None)["voice_caption"], "低い声")

    def test_seconds_and_duration_scale_passthrough(self) -> None:
        kwargs = self.kwargs(seconds=3.5, durationScale=1.25)
        self.assertEqual((kwargs["seconds"], kwargs["duration_scale"]), (3.5, 1.25))
        self.assertIsNone(self.kwargs(seconds=None)["seconds"])

    def test_no_removed_upstream_fields(self) -> None:
        kwargs = self.kwargs()
        for key in ("no_ref", "caption", "cfg_scale_caption"):
            self.assertNotIn(key, kwargs)

    def test_kwargs_are_valid_sampling_request_fields(self) -> None:
        import ast
        source = (Path(__file__).resolve().parents[2] / "_ExternalRepos" / "Irodori-TTS-v5-eval" / "irodori_tts" / "request.py")
        if not source.is_file():
            self.skipTest("upstream v5 checkout not available")
        tree = ast.parse(source.read_text(encoding="utf-8"))
        fields = {n.target.id for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "SamplingRequest"
                  for n in c.body if isinstance(n, ast.AnnAssign)}
        self.assertLessEqual(set(self.kwargs()), fields)


class RuntimeKeyTests(unittest.TestCase):
    def fields(self, precision=None):
        import irodori_v5_worker as worker
        env = {} if precision is None else {"IRODORI_TTS_COMPUTE_PRECISION": precision}
        with patch.dict(worker.os.environ, env, clear=False):
            if precision is None:
                worker.os.environ.pop("IRODORI_TTS_COMPUTE_PRECISION", None)
            return worker.runtime_key_fields(Path("m/int8-weight-only/model.safetensors"), Path("c/weights.pth"), "cuda")

    def test_quantized_variant_loads_in_bf16_with_fp32_codec(self) -> None:
        fields = self.fields("bf16")
        self.assertEqual((fields["model_precision"], fields["codec_precision"]), ("bf16", "fp32"))
        self.assertEqual(fields["checkpoint"], str(Path("m/int8-weight-only/model.safetensors")))
        self.assertEqual((fields["model_device"], fields["codec_device"]), ("cuda", "cuda"))

    def test_fp32_stays_the_default_and_unknown_precision_is_rejected(self) -> None:
        self.assertEqual(self.fields()["model_precision"], "fp32")
        self.assertEqual(self.fields("FP32")["model_precision"], "fp32")
        with self.assertRaises(RuntimeError):
            self.fields("fp16")

    def test_fields_match_the_pinned_upstream_runtime_key(self) -> None:
        import ast
        source = (Path(__file__).resolve().parents[2] / "_ExternalRepos" / "Irodori-TTS-v5-eval" / "irodori_tts" / "inference_runtime.py")
        if not source.is_file():
            self.skipTest("upstream v5 checkout not available")
        tree = ast.parse(source.read_text(encoding="utf-8"))
        fields = {n.target.id for c in tree.body if isinstance(c, ast.ClassDef) and c.name == "RuntimeKey"
                  for n in c.body if isinstance(n, ast.AnnAssign)}
        self.assertLessEqual(set(self.fields("bf16")), fields)

    def test_bf16_reaches_the_v5_worker_environment(self) -> None:
        import tempfile
        from server.modules import runtime_state
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine, model, codec = root / "engine", root / "model", root / "codec"
            checkpoint = model / "int8-weight-only" / "model.safetensors"
            checkpoint.parent.mkdir(parents=True)
            (model / "tokenizer").mkdir()
            engine.mkdir()
            codec.mkdir()
            checkpoint.write_bytes(b"model")
            (codec / "weights.pth").write_bytes(b"codec")
            python = root / "python"
            python.write_text("", encoding="utf-8")
            runtime = {"engine": {"pythonPath": str(python), "commit": "engine"}, "model": {
                "path": str(model), "codecPath": str(codec), "repo": "Aratako/Irodori-TTS-v5-Small-Quantized",
                "revision": "7d55569c9b1c54fc2713a4cf93e8d7d21187b3f1", "variantId": "pytorch-w8a16", "backend": "pytorch",
                "checkpointFile": "int8-weight-only/model.safetensors", "computePrecision": "bf16",
            }}
            with patch.object(runtime_state, "INFERENCE_WORKER", None), patch(
                "server.modules.tts_registry.selected_tts_runtime", return_value=runtime
            ), patch("server.modules.tts_registry.selected_model_capabilities", return_value=V5), patch.object(
                inference.subprocess, "Popen"
            ) as popen, patch.object(inference, "_managed_watermark_dir", return_value=Path("watermark")):
                inference.inference_worker_locked(engine)
        command, environment = popen.call_args.args[0], popen.call_args.kwargs["env"]
        self.assertTrue(command[1].endswith("irodori_v5_worker.py"))
        self.assertEqual(environment["IRODORI_TTS_CHECKPOINT"], str(checkpoint))
        self.assertEqual(environment["IRODORI_TTS_COMPUTE_PRECISION"], "bf16")
        self.assertEqual(environment["IRODORI_TTS_VARIANT_ID"], "pytorch-w8a16")


class V5WorkerSelectionTests(unittest.TestCase):
    def test_script_follows_expression_control(self) -> None:
        self.assertEqual(inference.worker_script_name(False, V5), "irodori_v5_worker.py")
        self.assertEqual(inference.worker_script_name(False, V41), "irodori_worker.py")
        self.assertEqual(inference.worker_script_name(False, {}), "irodori_worker.py")
        self.assertEqual(inference.worker_script_name(True, V41), "mlx_irodori_worker.py")

    def test_prepare_on_tags_model_sends_v5_shape(self) -> None:
        sent = []

        def exchange(engine, payload, *, background, should_cancel=None):
            sent.append(payload)
            return {"ok": True}

        with patch("server.modules.resource_coordinator.acquire_tts_memory"), \
                patch.object(inference, "engine_dir", return_value=Path("/engine")), \
                patch("server.modules.tts_registry.model_capabilities_for_selection", return_value=V5), \
                patch.object(inference, "_exchange_with_selected_worker", side_effect=exchange):
            inference.prepare_irodori_worker()
        payload = sent[0]
        self.assertEqual(payload["operation"], "prepare")
        self.assertIsNone(payload["output"])
        self.assertEqual(set(payload["cfg"]), {"text", "speaker", "voice", "style", "tag"})
        for stale in ("caption", "textCfg", "voiceCfg", "captionCfg"):
            self.assertNotIn(stale, payload)
        json.dumps(payload)
        import irodori_v5_worker
        irodori_v5_worker.build_sampling_kwargs(payload)


class MlxV5WorkerTests(unittest.TestCase):
    def test_v5_request_keeps_both_captions_and_all_scales(self) -> None:
        import mlx_irodori_worker as worker
        cfg = {"text": 1.0, "speaker": 2.0, "voice": 3.0, "style": 4.0, "tag": 6.0}
        kwargs = worker._generation_kwargs(request(cfg=cfg, styleCaption=" 静かに ", voiceCaption="", seconds=4), 9)
        self.assertEqual({key: kwargs[f"cfg_scale_{key}"] for key in cfg}, cfg)
        self.assertEqual((kwargs["style_caption"], kwargs["voice_caption"], kwargs["ref_audio"]), ("静かに", None, "ref.wav"))
        self.assertEqual((kwargs["t_schedule_mode"], kwargs["duration_scale"], kwargs["seconds"], kwargs["rng_seed"]), ("sway", 0.8, 4.0, 9))
        # `instruct`/`caption` would let mlx-audio decide which caption the text is.
        self.assertFalse({"instruct", "caption", "cfg_scale_caption"} & set(kwargs))

    def test_caption_over_the_limit_has_the_same_code_as_the_pytorch_worker(self) -> None:
        import io
        import mlx_irodori_worker as worker
        suffix = " tokens outside [1,256]; truncation is disabled"
        for message, expected in [("style: 300" + suffix, ("caption_too_long", "style")), ("text: 2000" + suffix, (None, None))]:
            out = io.StringIO()
            with patch.object(worker, "_load_model"), patch.object(worker, "synthesize", side_effect=ValueError(message)), \
                    patch.object(worker.sys, "stdin", io.StringIO("{}\n")), patch("traceback.print_exc"), \
                    patch("builtins.print", side_effect=lambda text, **_: out.write(text)):
                worker.main()
            payload = json.loads(out.getvalue().removeprefix(worker.RESULT_PREFIX))
            self.assertEqual((payload.get("code"), payload.get("caption")), expected)


class CaptionLimitTests(unittest.TestCase):
    def test_kind_from_the_exact_engine_message(self) -> None:
        import irodori_v5_worker as worker
        suffix = "; truncation is disabled"
        self.assertEqual(worker.caption_limit_kind(f"voice row 0: 300 tokens outside [1,256]{suffix}"), "voice")
        self.assertEqual(worker.caption_limit_kind(f"style row 2: 0 tokens outside [1,256]{suffix}"), "style")
        for other in ("text row 0: 300 tokens outside [1,256]" + suffix, "untagged text row 0: 9 tokens outside [1,5]",
                      "CUDA out of memory", "", "the voice row 0: 3 tokens outside [1,256]"):
            self.assertIsNone(worker.caption_limit_kind(other))

    def test_the_loop_emits_the_code_for_a_caption_error_and_none_for_others(self) -> None:
        import io
        import irodori_v5_worker as worker
        for message, expected in [("voice row 0: 300 tokens outside [1,256]; truncation is disabled", ("caption_too_long", "voice")),
                                  ("text row 0: 300 tokens outside [1,256]; truncation is disabled", (None, None))]:
            out = io.StringIO()
            with patch.object(worker, "synthesize", side_effect=ValueError(message)), \
                    patch.object(worker.sys, "stdin", io.StringIO("{}\n")), patch("traceback.print_exc"), \
                    patch("builtins.print", side_effect=lambda text, **_: out.write(text)):
                worker.main()
            payload = json.loads(out.getvalue().removeprefix(worker.RESULT_PREFIX))
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["error"], message)
            self.assertEqual((payload.get("code"), payload.get("caption")), expected)


if __name__ == "__main__":
    unittest.main()
