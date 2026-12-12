"""The v5 measurement tool counts a candidate run that fell back to eager as a failed route."""

from __future__ import annotations

import sys
import unittest
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import validate_v5_adapter as tool  # noqa: E402
import validate_v5_cases as cases  # noqa: E402

PROFILE = {"optimizationProfile": "scena-v5-mps-v1", "fallbackReason": None, "v5Candidates": ["V2"]}
FAILED = {"optimizationProfile": "upstream-eager", "fallbackReason": "optimized-path-failed"}
NOT_APPLICABLE = {"optimizationProfile": "upstream-eager", "fallbackReason": "no-applicable-candidate"}


class _Audio:
    shape = (1, 4)

    def cpu(self):
        return self


class _Torch:
    mps = SimpleNamespace(synchronize=lambda: None, driver_allocated_memory=lambda: 7)

    @staticmethod
    def equal(left, right):
        return True


class _Adapter:
    def __init__(self, reports):
        self.reports = list(reports)

    def clear_worker_caches(self):
        pass

    def run(self, runtime, request, **_kwargs):
        return runtime.synthesize(request), self.reports.pop(0)


class _Bench(tool.Bench):
    def request(self, route):
        return route


def _bench(reports, pairs=2):
    args = Namespace(device="mps", keep_cache=False, pairs=pairs, model_identity="model", variant="pytorch-fp32",
                     graph_min_steps=16)
    result = SimpleNamespace(audios=[_Audio()], stage_timings=[("sample_rf", 0.1)])
    runtime = SimpleNamespace(synthesize=lambda request, log_fn=None: result)
    return _Bench(args, _Torch(), runtime, _Adapter(reports), SimpleNamespace(generate_latents=lambda: None))


ROUTE = cases.Route("style-sway8-short-c1", {})


class FallbackAccountingTests(unittest.TestCase):
    def test_every_candidate_run_on_the_candidate_profile_is_measured(self) -> None:
        route = _bench([PROFILE] * 3).route(ROUTE, frozenset({"V2"}))
        self.assertTrue(route["bitIdentical"])
        self.assertEqual((route["fallbackRuns"], route["appliedCandidates"]), (0, ["V2"]))

    def test_a_later_fallback_fails_the_route_and_the_set(self) -> None:
        bench = _bench([PROFILE, PROFILE, FAILED])
        route = bench.route(ROUTE, frozenset({"V2"}))
        self.assertFalse(route["bitIdentical"])
        self.assertEqual((route["fallbackRuns"], route["fallbackReason"]), (1, "optimized-path-failed"))
        self.assertFalse(cases.passes_gate({**route, "medianGainPct": 50, "p95GainPct": 50}))
        self.assertIn("FAIL 1 fallback(s): optimized-path-failed", cases.table([{"candidates": ["V2"], "routes": [route]}]))

    def test_first_run_fallback_is_a_failure_and_not_applicable_is_excluded(self) -> None:
        failed = _bench([FAILED]).route(ROUTE, frozenset({"V2"}))
        self.assertEqual((failed["bitIdentical"], failed["fallbackReason"]), (False, "optimized-path-failed"))
        skipped = _bench([NOT_APPLICABLE]).route(ROUTE, frozenset({"V1"}))
        self.assertTrue(skipped["notApplicable"])
        measured = _bench([FAILED, PROFILE, PROFILE, PROFILE]).measure(frozenset({"V2"}), [ROUTE, ROUTE])
        self.assertFalse(measured["allBitIdentical"])
        clean = _bench([NOT_APPLICABLE, PROFILE, PROFILE, PROFILE]).measure(frozenset({"V2"}), [ROUTE, ROUTE])
        self.assertTrue(clean["allBitIdentical"])

    def test_missing_report_is_a_fallback(self) -> None:
        self.assertEqual(tool.fallback_reason({}), "missing-report")
        self.assertIsNone(tool.fallback_reason(PROFILE))


if __name__ == "__main__":
    unittest.main()
