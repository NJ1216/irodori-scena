"""Step-3 (emotion) guidance variation: first candidate exact, later ones varied, one call each."""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from server.modules.voice_design_generation import generate_candidate_clips
from server.modules.voice_design_variation import candidate_guidance, vary_guidance
from test_voice_design_v5_candidates import V5_CAPS, V41_CAPS, Harness, emotion_request

V5 = {"textCfg": 2.5, "voiceCfg": 3.0, "styleCfg": 6.0, "tagCfg": 6.0}


class VaryGuidanceTests(unittest.TestCase):
    def test_the_first_candidate_is_exact(self) -> None:
        self.assertEqual(vary_guidance(V5, 0, random.Random(1), True), V5)

    def test_later_candidates_stay_within_twenty_percent_rounded_and_clamped(self) -> None:
        for seed in range(200):
            rng = random.Random(seed)
            for value in (0.0, 0.3, 3.0, 6.0, 9.5, 10.0):
                out = vary_guidance({"voiceCfg": value, "styleCfg": value, "tagCfg": value, "textCfg": 2.5}, 1, rng, True)
                self.assertEqual(out["textCfg"], 2.5)
                for key in ("voiceCfg", "styleCfg", "tagCfg"):
                    self.assertGreaterEqual(out[key], 0.0)
                    self.assertLessEqual(out[key], 10.0)
                    self.assertEqual(out[key], round(out[key], 1))
                    if key != "tagCfg":
                        self.assertGreaterEqual(out[key], round(value * 0.8, 1) - 1e-9)
                        self.assertLessEqual(out[key], min(10.0, round(value * 1.2, 1)) + 1e-9)

    def test_v41_varies_only_the_speaker_scale(self) -> None:
        values = {"textCfg": 2.5, "voiceCfg": 4.5, "captionCfg": 3.5}
        outs = [vary_guidance(values, 1, random.Random(s), False) for s in range(50)]
        self.assertTrue(all(o["textCfg"] == 2.5 and o["captionCfg"] == 3.5 for o in outs))
        self.assertGreater(len({o["voiceCfg"] for o in outs}), 1)

    def test_v5_tag_scale_never_exceeds_the_larger_of_slider_and_6_5(self) -> None:
        for slider, ceiling in ((8.0, 8.0), (6.0, 6.5), (3.0, 6.5)):
            seen = [vary_guidance({"tagCfg": slider}, 1, random.Random(s), True)["tagCfg"] for s in range(400)]
            self.assertLessEqual(max(seen), ceiling)
        self.assertEqual(max(vary_guidance({"tagCfg": 6.0}, 1, random.Random(s), True)["tagCfg"] for s in range(400)), 6.5)

    def test_the_same_seed_reproduces_and_another_seed_differs(self) -> None:
        self.assertEqual(candidate_guidance(V5, 4, 77, True), candidate_guidance(V5, 4, 77, True))
        self.assertNotEqual(candidate_guidance(V5, 4, 77, True), candidate_guidance(V5, 4, 78, True))
        self.assertEqual(candidate_guidance(V5, 4, 77, True)[0], V5)


class VariedGenerationTests(unittest.TestCase):
    def run_generation(self, fail_seed: int | None = None):
        calls, discarded = [], []

        def generate(*, output: Path, seed: int, num_candidates: int, **settings):
            if seed == fail_seed:
                raise HTTPException(status_code=500, detail="x")
            calls.append((seed, num_candidates, settings["generation_settings"], output.name))
            return [output]

        cfgs = [{"voiceCfg": 1.0}, {"voiceCfg": 2.0}, {"voiceCfg": 3.0}]
        try:
            generate_candidate_clips(generate, lambda _p: 5.0, discarded.extend, output=Path("/m/b.wav"), seed=10, count=3,
                                     candidate_cfgs=cfgs, generation_settings={"steps": 40, "voiceCfg": 9.0})
        except HTTPException:
            pass
        return calls, discarded

    def test_each_candidate_is_its_own_call_with_its_own_seed_and_cfg(self) -> None:
        calls, discarded = self.run_generation()
        self.assertEqual([(c[0], c[1], c[2]["voiceCfg"], c[2]["steps"]) for c in calls], [(10, 1, 1.0, 40), (11, 1, 2.0, 40), (12, 1, 3.0, 40)])
        self.assertEqual(len({c[3] for c in calls}), 3)
        self.assertEqual(discarded, [])

    def test_a_failing_later_call_discards_the_produced_clips(self) -> None:
        calls, discarded = self.run_generation(fail_seed=12)
        self.assertEqual(len(calls), 2)
        self.assertEqual([p.name for p in discarded], [c[3] for c in calls])


class RouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def create(self, caps, count, **changes):
        harness = Harness(self.root, caps)
        with patch("server.modules.character_routes.secrets.randbelow", return_value=500):
            result = harness.create(emotion_request("joy", count=count, **changes))
        return harness, result["candidates"]

    def test_v5_emotion_candidates_store_the_scales_actually_sent(self) -> None:
        harness, candidates = self.create(V5_CAPS, 4)
        self.assertEqual([c["seed"] for c in candidates], [500, 501, 502, 503])
        self.assertEqual([call["num_candidates"] for call in harness.calls], [1, 1, 1, 1])
        self.assertEqual((candidates[0]["voiceCfg"], candidates[0]["styleCfg"], candidates[0]["tagCfg"]), (3.0, 6.0, 6.0))
        for candidate, request in zip(candidates, harness.requests):
            self.assertEqual((request["cfg"]["speaker"], request["cfg"]["style"], request["cfg"]["tag"]),
                             (candidate["voiceCfg"], candidate["styleCfg"], candidate["tagCfg"]))
            self.assertLessEqual(candidate["tagCfg"], 6.5)
        self.assertGreater(len({(c["voiceCfg"], c["styleCfg"], c["tagCfg"]) for c in candidates}), 1)

    def test_v41_emotion_varies_only_the_speaker_scale_and_stores_it(self) -> None:
        harness, candidates = self.create(V41_CAPS, 3)
        self.assertEqual(len(harness.calls), 3)
        self.assertEqual(candidates[0]["voiceCfg"], 4.5)
        self.assertEqual({c["captionCfg"] for c in candidates}, {3.5})
        self.assertEqual([c["voiceCfg"] for c in candidates], [c["generation_settings"]["voiceCfg"] for c in harness.calls])

    def test_a_single_emotion_candidate_and_baselines_are_not_varied(self) -> None:
        harness, candidates = self.create(V41_CAPS, 1)
        self.assertEqual(candidates[0]["voiceCfg"], 4.5)
        base = Harness(self.root, V5_CAPS)
        from test_voice_design_v5_candidates import baseline_request
        result = base.create(baseline_request(count=3))
        self.assertEqual([call["num_candidates"] for call in base.calls], [1, 2])
        self.assertEqual({c["voiceCfg"] for c in result["candidates"]}, {base.calls[0]["generation_settings"]["voiceCfg"]})


if __name__ == "__main__":
    unittest.main()
