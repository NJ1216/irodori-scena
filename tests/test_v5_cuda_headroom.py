"""v5 CUDA memory headroom: release cached blocks only on a nearly full CUDA device (fake torch)."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from server import irodori_v5_acceleration as adapter
from server import irodori_v5_worker as worker

GIB = 1024**3


def fake_torch(free_bytes=GIB, fail=False, calls=None):
    calls = [] if calls is None else calls
    torch = ModuleType("torch")
    torch.Tensor = type("Tensor", (), {})

    def mem_get_info(device=None):
        calls.append(("mem_get_info", device))
        if fail:
            raise RuntimeError("driver error")
        return free_bytes, 12 * GIB

    torch.cuda = SimpleNamespace(mem_get_info=mem_get_info, empty_cache=lambda: calls.append(("empty_cache",)))
    torch.mps = SimpleNamespace(empty_cache=lambda: calls.append(("mps_empty_cache",)))
    return torch, calls


def emptied(calls):
    return ("empty_cache",) in calls


class ReleaseCudaHeadroomTests(unittest.TestCase):
    def release(self, platform, torch):
        stats = {}
        with patch.dict(sys.modules, {"torch": torch}):
            return adapter.release_cuda_headroom(platform, "cuda:0", stats), stats

    def test_threshold_is_two_gib(self) -> None:
        self.assertEqual(adapter.CUDA_HEADROOM_BYTES, 2 * GIB)

    def test_releases_below_two_gib_and_reports_it(self) -> None:
        torch, calls = fake_torch(free_bytes=2 * GIB - 1)
        ran, stats = self.release("cuda", torch)
        self.assertTrue(ran)
        self.assertTrue(emptied(calls))
        self.assertEqual(stats, {"cudaCacheReleased": True})

    def test_keeps_the_cache_at_or_above_two_gib(self) -> None:
        for free in (2 * GIB, 8 * GIB):
            torch, calls = fake_torch(free_bytes=free)
            ran, stats = self.release("cuda", torch)
            self.assertFalse(ran)
            self.assertFalse(emptied(calls))
            self.assertEqual(stats, {})

    def test_other_platforms_never_touch_torch(self) -> None:
        for platform in ("mps", None):
            torch, calls = fake_torch(free_bytes=0)
            ran, _stats = self.release(platform, torch)
            self.assertFalse(ran)
            self.assertEqual(calls, [])

    def test_a_failing_check_is_swallowed(self) -> None:
        torch, calls = fake_torch(fail=True)
        ran, stats = self.release("cuda", torch)
        self.assertFalse(ran)
        self.assertEqual(stats, {})
        self.assertFalse(emptied(calls))

    def test_a_missing_torch_is_swallowed(self) -> None:
        with patch.dict(sys.modules, {"torch": None}):
            self.assertFalse(adapter.release_cuda_headroom("cuda", "cuda:0", {}))


class WorkerReleaseTests(unittest.TestCase):
    def run_after(self, device, torch, execution):
        with patch.object(worker, "_RUNTIME", SimpleNamespace(model_device=device)), \
                patch.dict(sys.modules, {"torch": torch}):
            worker.release_after_request(execution)

    def test_success_records_the_release_in_the_stats(self) -> None:
        torch, calls = fake_torch(free_bytes=GIB)
        execution = {"optimizationStats": {"device": "cuda:0"}}
        self.run_after("cuda:0", torch, execution)
        self.assertTrue(emptied(calls))
        self.assertTrue(execution["optimizationStats"]["cudaCacheReleased"])

    def test_failure_path_releases_without_an_execution_report(self) -> None:
        torch, calls = fake_torch(free_bytes=GIB)
        self.run_after("cuda", torch, None)
        self.assertTrue(emptied(calls))

    def test_plenty_of_room_or_mps_or_cpu_does_nothing(self) -> None:
        for device, free in (("cuda:0", 6 * GIB), ("mps", 0), ("cpu", 0)):
            torch, calls = fake_torch(free_bytes=free)
            execution = {"optimizationStats": {}}
            self.run_after(device, torch, execution)
            self.assertFalse(emptied(calls), device)
            self.assertEqual(execution["optimizationStats"], {})

    def test_no_loaded_runtime_does_nothing(self) -> None:
        torch, calls = fake_torch(free_bytes=0)
        with patch.object(worker, "_RUNTIME", None), patch.dict(sys.modules, {"torch": torch}):
            worker.release_after_request({})
        self.assertEqual(calls, [])

    def test_a_broken_execution_report_never_raises(self) -> None:
        torch, _calls = fake_torch(free_bytes=0)
        self.run_after("cuda", torch, {"optimizationStats": "not-a-dict"})

    def test_the_request_loop_releases_after_success_and_after_failure(self) -> None:
        for outcome in ("ok", "boom"):
            released = []

            def synthesize(_request, _outcome=outcome):
                if _outcome == "boom":
                    raise RuntimeError("boom")
                return [], {}

            lines = ['{"operation": "synthesize"}\n']
            with patch.object(worker, "synthesize", synthesize), patch.object(worker, "emit", lambda payload: None), \
                    patch.object(worker, "release_after_request", lambda execution=None: released.append(execution)), \
                    patch.object(worker, "clear_worker_caches", lambda: None), patch.object(worker.sys, "stdin", lines):
                worker.main()
            self.assertEqual(len(released), 1, outcome)


class CalibrationReleaseTests(unittest.TestCase):
    def calibrate(self, device, torch, optimized_error=None):
        order = []
        runtime = SimpleNamespace(model_device=device)

        def synthesize(request, log_fn=None):
            order.append("eager")
            return SimpleNamespace(sample_rate=1, audios=None, audio=1)

        def optimized(*_args, **_kwargs):
            order.append("adapter")
            if optimized_error:
                raise optimized_error
            return SimpleNamespace(sample_rate=1, audios=None, audio=1)

        runtime.synthesize = synthesize
        decision = adapter.Decision(adapter.CALIBRATE_PROFILE, None, "sway-16-no-reference", frozenset({"V2"}), "key")
        stats = {}
        with patch.dict(sys.modules, {"torch": torch}), patch.object(adapter, "_optimized", optimized), \
                patch.object(adapter, "worker_cache", lambda _runtime: SimpleNamespace(clear=lambda: None)):
            adapter._calibrate_route(runtime, SimpleNamespace(), decision, None, stats)
        return order, stats

    def test_cuda_calibration_records_the_release(self) -> None:
        torch, calls = fake_torch(free_bytes=GIB)
        order, stats = self.calibrate("cuda:0", torch)
        self.assertEqual(order, ["eager", "adapter"])
        self.assertTrue(emptied(calls))
        self.assertTrue(stats["cudaCacheReleased"])

    def test_release_comes_after_eager_and_before_the_adapter(self) -> None:
        events = []
        torch, _ = fake_torch(free_bytes=GIB)
        torch.cuda.empty_cache = lambda: events.append("release")
        runtime = SimpleNamespace(model_device="cuda:0")
        runtime.synthesize = lambda request, log_fn=None: events.append("eager") or SimpleNamespace(
            sample_rate=1, audios=None, audio=1)
        decision = adapter.Decision(adapter.CALIBRATE_PROFILE, None, "r", frozenset({"V2"}), "key")

        def optimized(*_args, **_kwargs):
            events.append("adapter")
            return SimpleNamespace(sample_rate=1, audios=None, audio=1)

        with patch.dict(sys.modules, {"torch": torch}), patch.object(adapter, "_optimized", optimized), \
                patch.object(adapter, "worker_cache", lambda _runtime: SimpleNamespace(clear=lambda: None)):
            adapter._calibrate_route(runtime, SimpleNamespace(), decision, None, {})
        self.assertEqual(events, ["eager", "release", "adapter"])

    def test_no_release_with_room_or_off_cuda(self) -> None:
        for device, free in (("cuda:0", 6 * GIB), ("mps", 0)):
            torch, calls = fake_torch(free_bytes=free)
            _order, stats = self.calibrate(device, torch)
            self.assertFalse(emptied(calls), device)
            self.assertNotIn("cudaCacheReleased", stats)


class V41IsUntouchedTests(unittest.TestCase):
    def test_v41_modules_do_not_use_the_v5_release(self) -> None:
        from pathlib import Path

        server = Path(__file__).resolve().parents[1] / "server"
        for name in ("irodori_worker.py", "irodori_acceleration_adapter.py", "irodori_cuda_calibration.py"):
            self.assertNotIn("release_cuda_headroom", (server / name).read_text(encoding="utf-8"), name)


if __name__ == "__main__":
    unittest.main()
