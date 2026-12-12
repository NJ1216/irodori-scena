from __future__ import annotations

import scena_test_isolation  # noqa: F401
import contextlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from server import irodori_load_adapter as load_adapter
from server import irodori_v5_acceleration as adapter
from server import irodori_v5_candidates as candidates
from server import irodori_v5_conditions as conditions
from server.irodori_acceleration_adapter import TensorLru
from server.irodori_cuda_calibration import CalibrationStore


def _runtime(device="mps", **overrides):
    values = dict(
        model_device=device, model_cfg=SimpleNamespace(flow_parameterization="rf_velocity"),
        key=SimpleNamespace(codec_deterministic_encode=True), _model_dtype="torch.float32",
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _request(**overrides):
    values = dict(text="<laugh>ふふ", style_caption="静かに", voice_caption=None, ref_wav=None, num_steps=16,
                  t_schedule_mode="sway", num_candidates=1, cfg_guidance_mode="independent", seconds=None)
    values.update(overrides)
    return SimpleNamespace(**values)


def _select(runtime=None, request=None, **kwargs):
    kwargs.setdefault("engine_commit", adapter.V5_ENGINE)
    kwargs.setdefault("model_identity", adapter.V5_MODEL)
    engine, model = kwargs.pop("engine_commit"), kwargs.pop("model_identity")
    return adapter.select_profile(runtime or _runtime(), engine, model, request or _request(), **kwargs)


@contextlib.contextmanager
def _verified_sources():
    with patch.object(adapter, "shape_mismatch", lambda _enabled: None):
        yield


class GatingTests(unittest.TestCase):
    def test_unverified_inputs_stay_upstream_eager_with_a_reason(self) -> None:
        cases = {
            "unverified-engine": dict(engine_commit="other"),
            "unverified-model": dict(model_identity="Aratako/Irodori-TTS-v5-Small@other"),
            "unsupported-device": dict(runtime=_runtime("cpu")),
            "nondeterministic-codec": dict(runtime=_runtime(key=SimpleNamespace(codec_deterministic_encode=False))),
            "api-shape-mismatch": dict(runtime=_runtime(model_cfg=SimpleNamespace(flow_parameterization="meanflow"))),
            "unsupported-request": dict(request=_request(cfg_guidance_mode="alternating")),
        }
        for reason, kwargs in cases.items():
            with self.subTest(reason=reason):
                decision = _select(candidates={"V2"}, **kwargs)
                self.assertEqual((decision.profile, decision.fallback_reason), (adapter.EAGER_PROFILE, reason))

    def test_quantized_distribution_is_verified_on_cuda_only(self) -> None:
        decision = _select(model_identity=adapter.V5_QUANTIZED_MODEL, candidates={"V2"})
        self.assertEqual(decision.fallback_reason, "unverified-model")
        with _verified_sources():
            decision = _select(runtime=_runtime("cuda"), model_identity=adapter.V5_QUANTIZED_MODEL,
                               candidates={"V2"}, variant_id="pytorch-w8a16")
        self.assertEqual(decision.profile, adapter.CUDA_PROFILE)

    def test_lora_reference_embedding_and_advanced_options_are_unsupported(self) -> None:
        for overrides in ({"lora_adapter_dir": "x"}, {"ref_embed": "e.pt"}, {"speaker_uncond_mode": "noise"},
                          {"rescale_k": 1.0}, {"speaker_kv_scale": 1.2}):
            with self.subTest(overrides=overrides):
                self.assertEqual(_select(request=_request(**overrides), candidates={"V2"}).fallback_reason,
                                 "unsupported-request")

    def test_promotion_table_matches_the_measured_decision(self) -> None:
        self.assertEqual(adapter.PROMOTED, {"mps": frozenset({"V7"}), "cuda": frozenset({"V1", "V2", "V3", "V7"})})
        # V7 acts at load time only, so MPS generation calls stay upstream eager.
        decision = _select(runtime=_runtime("mps"))
        self.assertEqual((decision.profile, decision.fallback_reason), (adapter.EAGER_PROFILE, adapter.NOT_PROMOTED))
        with _verified_sources(), patch.object(adapter, "_cuda_identity", lambda _runtime: ("gpu", "torch", "cuda")):
            with tempfile.TemporaryDirectory() as directory:
                store = CalibrationStore(Path(directory) / "calibration.json")
                pending = _select(runtime=_runtime("cuda"), calibration=store)
        self.assertEqual((pending.profile, pending.candidates), (adapter.CALIBRATE_PROFILE, frozenset({"V1", "V2", "V3"})))

    def test_promoted_candidates_select_the_platform_profile(self) -> None:
        with _verified_sources(), patch.dict(adapter.PROMOTED, {"mps": frozenset({"V2", "V3", "V7"})}):
            decision = _select()
        self.assertEqual(decision.profile, adapter.MPS_PROFILE)
        self.assertEqual(decision.candidates, frozenset({"V2", "V3"}))
        self.assertIsNone(decision.graph_work_limit)

    def test_graph_work_limit_follows_variant_and_steps(self) -> None:
        self.assertEqual(candidates.graph_work_limit("pytorch-fp32", 16), candidates.GRAPH_WORK_LIMIT_FP32)
        self.assertEqual(candidates.graph_work_limit("pytorch-w4a16", 39), candidates.GRAPH_WORK_LIMIT_QUANTIZED)
        self.assertEqual(candidates.graph_work_limit("pytorch-w4a16", 16), candidates.GRAPH_WORK_LIMIT_QUANTIZED)
        for variant in ("pytorch-w8a16", "pytorch-w4a16"):
            self.assertEqual(candidates.graph_work_limit(variant, 8), candidates.GRAPH_WORK_LIMIT_QUANTIZED_FEW_STEPS)
            self.assertIsNone(candidates.graph_work_limit(variant, 40))
        # Quantized below 16 steps: short lines (56 / 72 frames) kept, medium (195 / 211) skipped.
        self.assertTrue(72 <= candidates.GRAPH_WORK_LIMIT_QUANTIZED_FEW_STEPS < 195)
        self.assertIsNone(candidates.graph_work_limit("pytorch-fp32", 40))
        # Between the measured routes: FP32 medium-c1 (1 x 195) kept, medium-c2 (2 x 195) skipped;
        # quantized long-c1 (499) kept, long-c2 (2 x 499) skipped.
        self.assertTrue(195 <= candidates.GRAPH_WORK_LIMIT_FP32 < 390)
        self.assertTrue(499 <= candidates.GRAPH_WORK_LIMIT_QUANTIZED < 998)
        with _verified_sources():
            cuda = _runtime("cuda")
            self.assertEqual(_select(runtime=cuda, candidates={"V1", "V2"}).graph_work_limit, 300)
            self.assertEqual(_select(runtime=cuda, candidates={"V1"}, variant_id="pytorch-w8a16").graph_work_limit, 750)
            self.assertEqual(_select(runtime=cuda, request=_request(num_steps=8), candidates={"V1"},
                                     variant_id="pytorch-w8a16").graph_work_limit, 120)
            self.assertIsNone(_select(runtime=cuda, request=_request(num_steps=40, t_schedule_mode="linear"),
                                      candidates={"V1"}).graph_work_limit)
            self.assertIsNone(_select(runtime=cuda, request=_request(num_steps=8), candidates={"V1", "V2"}).graph_work_limit)

    def test_graphs_are_cuda_only_and_skip_fp32_below_the_step_minimum(self) -> None:
        with _verified_sources():
            self.assertEqual(_select(candidates={"V1"}).fallback_reason, "no-applicable-candidate")
            cuda = _runtime("cuda")
            self.assertEqual(_select(runtime=cuda, request=_request(num_steps=8), candidates={"V1", "V2"}).candidates,
                             frozenset({"V2"}))
            self.assertEqual(_select(runtime=cuda, request=_request(num_steps=8), candidates={"V1"},
                                     graph_min_steps=0).candidates, frozenset({"V1"}))
            self.assertEqual(_select(runtime=cuda, request=_request(num_steps=8), candidates={"V1"},
                                     variant_id="pytorch-w8a16").candidates, frozenset({"V1"}))

    def test_changed_upstream_source_disables_the_candidate(self) -> None:
        decision = _select(candidates={"V3"})
        self.assertEqual(decision.fallback_reason, "api-shape-mismatch:V3")

        def upstream():
            return 1

        digest = candidates.source_digest(upstream)
        with patch.dict(candidates._SOURCES, {name: digest for name in candidates._SOURCES}):
            self.assertIsNone(candidates.shape_mismatch(frozenset({"V2", "V3"}), lambda _name: upstream))
        self.assertEqual(candidates.shape_mismatch(frozenset({"V2"}), lambda _name: None), "V2")


class CudaCalibrationTests(unittest.TestCase):
    def test_production_cuda_calibrates_then_follows_the_recorded_outcome(self) -> None:
        identity = ("NVIDIA GeForce RTX 4070 Ti", "2.10.0+cu128", "12.8")
        with tempfile.TemporaryDirectory() as directory, _verified_sources(), \
                patch.object(adapter, "_cuda_identity", lambda _runtime: identity), \
                patch.dict(adapter.PROMOTED, {"cuda": frozenset({"V1", "V2"})}):
            store = CalibrationStore(Path(directory) / "calibration.json")
            runtime = _runtime("cuda")
            self.assertEqual(_select(runtime=runtime).fallback_reason, "cuda-route-not-promoted")
            pending = _select(runtime=runtime, calibration=store)
            self.assertEqual(pending.profile, adapter.CALIBRATE_PROFILE)
            self.assertIn("V1+V2", pending.calibration_key)
            self.assertIsNone(pending.graph_work_limit)
            self.assertIn("captions-style|tags", pending.calibration_key)
            store.record(pending.calibration_key, "promoted")
            self.assertEqual(_select(runtime=runtime, calibration=store).profile, adapter.CUDA_PROFILE)
            other = _select(runtime=runtime, request=_request(text="ふふ"), calibration=store)
            self.assertEqual(other.profile, adapter.CALIBRATE_PROFILE)
            store.record(other.calibration_key, "rejected")
            self.assertEqual(_select(runtime=runtime, request=_request(text="ふふ"), calibration=store).fallback_reason,
                             "cuda-calibration-rejected")
            self.assertEqual(_select(runtime=runtime, calibration=store, variant_id="pytorch-w8a8").fallback_reason,
                             "cuda-variant-unsupported")
            # Other CFG branch sets pack other shapes, so they are calibrated separately.
            for change in ({"cfg_scale_style": 0.0}, {"cfg_min_t_tag": 0.5, "cfg_scale_tag": 3.0}, {"sway_coeff": -0.5}):
                with self.subTest(change=change):
                    self.assertNotEqual(_select(runtime=runtime, request=_request(**change), calibration=store).calibration_key,
                                        pending.calibration_key)
            self.assertEqual(_select(runtime=runtime, request=_request(cfg_scale_style=4.0), calibration=store).profile,
                             adapter.CUDA_PROFILE)


class _Result:
    def __init__(self):
        self.stage_timings = [("sample_rf", 0.5)]


class RunTests(unittest.TestCase):
    def tearDown(self) -> None:
        adapter.clear_worker_caches()

    def test_eager_decision_calls_upstream_once_and_reports_the_reason(self) -> None:
        runtime = _runtime()
        calls = []
        runtime.synthesize = lambda request, log_fn=None: calls.append(request) or _Result()
        _result, report = adapter.run(runtime, _request(), engine_commit=adapter.V5_ENGINE, model_identity=adapter.V5_MODEL)
        self.assertEqual(len(calls), 1)
        self.assertEqual((report["optimizationProfile"], report["fallbackReason"]), ("upstream-eager", adapter.NOT_PROMOTED))
        self.assertEqual(report["stageTimingsMs"]["sample_rf"], 500.0)

    def test_optimized_failure_clears_cache_and_makes_one_eager_attempt(self) -> None:
        for message, cleared in (("boom", False), ("MPS backend out of memory", True)):
            with self.subTest(message=message):
                runtime = _runtime()
                attempts = []

                def synthesize(request, log_fn=None, _attempts=attempts, _message=message):
                    _attempts.append(request)
                    if len(_attempts) == 1:
                        raise RuntimeError(_message)
                    return _Result()

                runtime.synthesize = synthesize
                cache = adapter.worker_cache(runtime)
                cache.put(("x",), "value", 1)
                released = []
                with _verified_sources(), patch.object(adapter, "applied", lambda *a, **k: contextlib.nullcontext()), \
                        patch.object(adapter, "_release_allocator", lambda platform, stats: released.append(platform)):
                    _result, report = adapter.run(runtime, _request(), engine_commit=adapter.V5_ENGINE,
                                                  model_identity=adapter.V5_MODEL, candidates={"V2"})
                self.assertEqual(len(attempts), 2)
                self.assertIsNone(cache.get(("x",)))
                self.assertEqual(report["fallbackReason"], "optimized-path-failed")
                self.assertEqual(released, ["mps"] if cleared else [])
                adapter.clear_worker_caches()

    def test_failed_attempt_counters_are_not_reported_as_candidate_stats(self) -> None:
        runtime, attempts = _runtime(), []

        def synthesize(request, log_fn=None):
            attempts.append(request)
            if len(attempts) == 1:
                raise RuntimeError("boom")
            return _Result()

        @contextlib.contextmanager
        def counting(*_args, stats, **_kwargs):
            stats["conditionEncodes"] = 1
            yield

        runtime.synthesize = synthesize
        with _verified_sources(), patch.object(adapter, "applied", counting):
            _result, report = adapter.run(runtime, _request(), engine_commit=adapter.V5_ENGINE,
                                          model_identity=adapter.V5_MODEL, candidates={"V2"})
        stats = report["optimizationStats"]
        self.assertNotIn("conditionEncodes", stats)
        self.assertEqual(stats["failedAttempt"], {"conditionEncodes": 1})

    def test_out_of_memory_during_calibration_releases_the_allocator(self) -> None:
        runtime = _runtime("cuda")
        runtime.synthesize = lambda request, log_fn=None: _Result()
        released = []
        decision = adapter.Decision(adapter.CALIBRATE_PROFILE, None, "sway-16-no-reference", frozenset({"V2"}), "key")
        outcome = {"status": "deferred", "detail": "OutOfMemoryError: CUDA out of memory"}
        with patch.object(adapter, "calibrate", lambda eager, optimized: (eager(), dict(outcome))), \
                patch.object(adapter, "_release_allocator", lambda platform, stats: released.append(platform)):
            _result, decision = adapter._calibrate_route(runtime, _request(), decision, None, {})
        self.assertEqual(released, ["cuda"])
        self.assertEqual(decision.fallback_reason, "cuda-calibration-deferred")

    def test_report_lists_only_the_candidates_that_ran(self) -> None:
        runtime = _runtime("cuda")
        runtime.synthesize = lambda request, log_fn=None: _Result()

        @contextlib.contextmanager
        def skipping(*_args, stats, graph_work_limit, **_kwargs):
            self.assertEqual(graph_work_limit, 300)
            stats["graphSkipped"] = "work-too-large"
            yield

        with _verified_sources(), patch.object(adapter, "applied", skipping):
            _result, report = adapter.run(runtime, _request(), engine_commit=adapter.V5_ENGINE,
                                          model_identity=adapter.V5_MODEL, candidates={"V1", "V2"})
        adapter.clear_worker_caches()
        self.assertEqual((report["optimizationProfile"], report["v5Candidates"]), (adapter.CUDA_PROFILE, ["V2"]))

    def test_eager_failure_is_not_retried(self) -> None:
        runtime = _runtime()
        runtime.synthesize = lambda request, log_fn=None: (_ for _ in ()).throw(ValueError("bad"))
        with self.assertRaises(ValueError):
            adapter.run(runtime, _request(), engine_commit=adapter.V5_ENGINE, model_identity=adapter.V5_MODEL)

    def test_identity_covers_captions_reference_and_candidate_count(self) -> None:
        runtime = _runtime()
        with tempfile.TemporaryDirectory() as directory:
            reference = Path(directory) / "ref.wav"
            reference.write_bytes(b"1")
            base = adapter.identity(runtime, _request(ref_wav=str(reference)), adapter.V5_ENGINE)
            for change in ({"voice_caption": "低い声"}, {"style_caption": "速く"}, {"num_candidates": 2},
                           {"text": "ふふ"}, {"seconds": 2.0}):
                with self.subTest(change=change):
                    changed = adapter.identity(runtime, _request(ref_wav=str(reference), **change), adapter.V5_ENGINE)
                    self.assertNotEqual(base, changed)
            reference.write_bytes(b"22")
            self.assertNotEqual(base, adapter.identity(runtime, _request(ref_wav=str(reference)), adapter.V5_ENGINE))


_CPU = SimpleNamespace(type="cpu")


class _Tensor:
    def __init__(self, data, size=4):
        self.data, self.shape, self.dtype, self.device, self._size = data, (len(data),), "long", _CPU, size

    def is_floating_point(self):
        return False

    def element_size(self):
        return 1

    def numel(self):
        return self._size


_TORCH = SimpleNamespace(equal=lambda a, b: a.data == b.data)


def _batch(text=(1, 2), voice=(3,)):
    return {"text_ids": _Tensor(list(text)), "voice_ids": _Tensor(list(voice))}


class _Model:
    training = False

    def __init__(self):
        self.encodes, self.durations = [], []

    def encode_conditions(self, batch, *, include_prefix=True):
        self.encodes.append(include_prefix)
        return SimpleNamespace(text=batch["text_ids"])

    def duration_log_frames(self, conditions, text_ids):
        self.durations.append(text_ids)
        return _Tensor([len(self.durations)])


class SharedConditionTests(unittest.TestCase):
    def test_one_call_shares_identical_inputs_and_restores_the_model(self) -> None:
        model, stats = _Model(), {}
        with conditions.shared_conditions(_TORCH, model, TensorLru(1024), ("key",), stats):
            first = model.encode_conditions(_batch(), include_prefix=False)
            self.assertIs(model.encode_conditions(_batch(), include_prefix=False), first)
            model.encode_conditions(_batch(text=(9,)), include_prefix=False)
            model.encode_conditions(_batch(), include_prefix=True)
        self.assertEqual(model.encodes, [False, False, True])
        self.assertEqual(stats["conditionShared"], 1)
        self.assertNotIn("encode_conditions", model.__dict__)
        self.assertNotIn("duration_log_frames", model.__dict__)

    def test_retake_reuses_encoding_and_duration_only_for_identical_inputs(self) -> None:
        model, cache = _Model(), TensorLru(1024)
        for _ in range(2):
            with conditions.shared_conditions(_TORCH, model, cache, ("key",), {}):
                batch = _batch()
                encoded = model.encode_conditions(batch, include_prefix=False)
                duration = model.duration_log_frames(encoded, batch["text_ids"])
        self.assertEqual((len(model.encodes), len(model.durations)), (1, 1))
        self.assertEqual(duration.data, [1])
        with conditions.shared_conditions(_TORCH, model, cache, ("key",), {}):
            model.encode_conditions(_batch(voice=(4,)), include_prefix=False)
        self.assertEqual(len(model.encodes), 2)

    def test_duration_of_other_text_ids_is_not_cached(self) -> None:
        model = _Model()
        with conditions.shared_conditions(_TORCH, model, TensorLru(1024), ("key",), {}):
            batch = _batch()
            encoded = model.encode_conditions(batch, include_prefix=False)
            model.duration_log_frames(encoded, _Tensor([1, 2]))
            model.duration_log_frames(encoded, _Tensor([1, 2]))
        self.assertEqual(len(model.durations), 2)

    def test_entries_respect_the_byte_budget(self) -> None:
        model, cache = _Model(), TensorLru(5)
        with conditions.shared_conditions(_TORCH, model, cache, ("key",), {}):
            model.encode_conditions(_batch(), include_prefix=False)
        self.assertEqual(cache.bytes, 0)
        self.assertEqual(conditions.tensor_bytes(SimpleNamespace()), 0)


class LoadAdapterV5Tests(unittest.TestCase):
    def test_v5_load_skip_requires_promotion_verified_pair_and_gpu(self) -> None:
        model = adapter.V5_MODEL
        self.assertTrue(load_adapter.v5_eligible(engine_commit=adapter.V5_ENGINE, model_identity=model, device="mps", enabled=True))
        self.assertTrue(load_adapter.v5_eligible(engine_commit=adapter.V5_ENGINE, model_identity=model, device="cuda", enabled=True))
        # Quantized checkpoints only after their own load check passed for that format.
        quantized = dict(engine_commit=adapter.V5_ENGINE, model_identity=adapter.V5_QUANTIZED_MODEL, enabled=True,
                         variant_id="pytorch-w8a16")
        # Only the two load-checked formats.
        self.assertEqual(load_adapter.V5_VERIFIED_QUANTIZED_VARIANTS, frozenset({"pytorch-w8a16", "pytorch-w4a16"}))
        self.assertTrue(load_adapter.v5_eligible(device="cuda", **quantized))
        self.assertTrue(load_adapter.v5_eligible(device="cuda", **{**quantized, "variant_id": "pytorch-w4a16"}))
        self.assertFalse(load_adapter.v5_eligible(device="mps", **quantized))
        self.assertFalse(load_adapter.v5_eligible(device="cuda", **{**quantized, "variant_id": "pytorch-w8a8"}))
        self.assertFalse(load_adapter.v5_eligible(engine_commit=adapter.V5_ENGINE, model_identity=model, device="mps", enabled=False))
        self.assertFalse(load_adapter.v5_eligible(engine_commit="other", model_identity=model, device="mps", enabled=True))
        self.assertFalse(load_adapter.v5_eligible(engine_commit=adapter.V5_ENGINE, model_identity=model, device="cpu", enabled=True))
        self.assertFalse(load_adapter.v5_eligible(engine_commit=adapter.V5_ENGINE, model_identity=adapter.V5_QUANTIZED_MODEL,
                                                  device="mps", enabled=True))

    def test_v5_load_skip_requires_the_pinned_engine_sources(self) -> None:
        model = adapter.V5_MODEL
        upstream = SimpleNamespace(TextToLatentRFDiT=object)
        kwargs = dict(checkpoint_module=upstream, torch=None, engine_commit=adapter.V5_ENGINE,
                      model_identity=adapter.V5_MODEL, device="mps", enabled=True)
        # No engine is imported here, so the V7 sources cannot be verified: no patch.
        self.assertFalse(load_adapter.v5_sources_verified())
        self.assertIsInstance(load_adapter.v5_load_scope(**kwargs), contextlib.nullcontext)
        with patch.object(load_adapter, "v5_sources_verified", lambda: True):
            self.assertNotIsInstance(load_adapter.v5_load_scope(**kwargs), contextlib.nullcontext)
        self.assertEqual(candidates.shape_mismatch(frozenset({"V7"}), lambda _name: None), "V7")
        self.assertIsInstance(load_adapter.v5_load_scope(checkpoint_module=None, torch=None, engine_commit="other",
                                                         model_identity=model, device="mps", enabled=True),
                              contextlib.nullcontext)
        self.assertEqual(load_adapter.V5_ENGINE, adapter.V5_ENGINE)
        self.assertEqual(load_adapter.V5_MODELS, {adapter.V5_MODEL, adapter.V5_QUANTIZED_MODEL})


class CatalogPinTests(unittest.TestCase):
    def test_pins_match_the_catalogued_engine_and_models(self) -> None:
        from server.modules.tts_catalog import V5_ENGINE_COMMIT, V5_MODEL_REPO, V5_MODEL_REVISION
        from server.modules.tts_windows_quantized_variants import V5_QUANTIZED_REPO, V5_QUANTIZED_REVISION

        self.assertEqual(adapter.V5_ENGINE, V5_ENGINE_COMMIT)
        self.assertEqual(adapter.V5_MODEL, f"{V5_MODEL_REPO}@{V5_MODEL_REVISION}")
        self.assertEqual(adapter.V5_QUANTIZED_MODEL, f"{V5_QUANTIZED_REPO}@{V5_QUANTIZED_REVISION}")


if __name__ == "__main__":
    unittest.main()
