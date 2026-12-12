"""Bit identity of the v5 candidates V2, V3 and V7 against upstream eager on the engine's tiny model (CPU).

Needs the v5 engine and its Python (torch, transformers); skipped elsewhere.  Run from
the repository root with the engine's interpreter:

    IRODORI_V5_ENGINE_DIR=../_ExternalRepos/Irodori-TTS-v5-eval \
        ../_ExternalRepos/Irodori-TTS-v5-eval/.venv/bin/python -m unittest discover -s tests \
        -p test_v5_acceleration_equivalence.py

The SCENA modules are imported by file name (not through `server`) so the backend and its
dependencies are not needed in the engine's environment.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = Path(os.environ.get("IRODORI_V5_ENGINE_DIR", ROOT.parent / "_ExternalRepos" / "Irodori-TTS-v5-eval")).resolve()
for path in (ENGINE, ROOT / "server"):
    if path.is_dir() and str(path) not in sys.path:
        sys.path.insert(0, str(path))

try:
    import torch

    import irodori_tts.checkpoint as checkpoint_module
    import irodori_tts.inference_runtime  # noqa: F401 - the source pins cover runtime methods.
    from irodori_tts.generation import generate_latents
    from irodori_tts.guidance import CfgGuidance
except ImportError as error:  # The app environment has no torch or engine.
    torch = None
    _SKIP = f"v5 engine unavailable: {error}"
else:
    _SKIP = ""


def _support():
    spec = importlib.util.spec_from_file_location("v5_engine_test_support", ENGINE / "tests" / "support.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _validator():
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import validate_v5_adapter

    return validate_v5_adapter


@unittest.skipIf(torch is None, _SKIP)
class V5CandidateEquivalenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import irodori_load_adapter
        import irodori_v5_candidates
        import irodori_v5_conditions
        from irodori_acceleration_adapter import TensorLru

        cls.candidates, cls.conditions, cls.load_adapter = irodori_v5_candidates, irodori_v5_conditions, irodori_load_adapter
        cls.TensorLru = TensorLru
        cls.support = _support()
        torch.set_num_threads(2)

    def _model_and_batch(self):
        torch.manual_seed(3)
        model = self.support.tiny_model(use_duration_predictor=True).eval()
        self.support.make_nonzero(model)
        batch = self.support.batch()
        # Row 0 has tags (a partial tag pack), row 1 does not.
        batch["untagged_ids"] = batch["text_ids"].clone()
        batch["untagged_mask"] = batch["text_mask"].clone()
        batch["untagged_mask"][0, -2:] = False
        batch["untagged_mask"][1] = False
        return model, batch

    def _generate(self, model, batch, seed=(11, 12)):
        with torch.inference_mode():
            duration = model.duration_from_batch(batch)
            latents = generate_latents(model, batch, [10, 7], seed=list(seed), num_steps=6, guidance=CfgGuidance(),
                                       rf_options={"t_schedule_mode": "sway", "sway_coeff": -1.0})
        return duration, latents

    def _patched(self, name, model, cache=None, stats=None):
        candidates = self.candidates
        if name == "V2":
            return self.conditions.shared_conditions(torch, model, cache or self.TensorLru(1 << 24), ("tiny",),
                                                     {} if stats is None else stats)
        if name == "V3":
            return candidates.patched_attention(torch, model)
        raise AssertionError(name)

    def test_each_sampling_candidate_matches_upstream_eager_bitwise(self) -> None:
        model, batch = self._model_and_batch()
        eager_duration, eager = self._generate(model, batch)
        for name in ("V2", "V3"):
            with self.subTest(candidate=name):
                stats = {}
                with self._patched(name, model, stats=stats) as handle:
                    duration, latents = self._generate(model, batch)
                    if name == "V3":
                        self.assertTrue(handle.rotary)
                if name == "V2":
                    self.assertEqual((stats["conditionEncodes"], stats["conditionShared"]), (1, 1))
                self.assertTrue(torch.equal(duration, eager_duration))
                self.assertTrue(torch.equal(latents, eager))
                self.assertNotIn("encode_conditions", model.__dict__)
                self.assertTrue(all("forward" not in block.attention.__dict__ for block in model.blocks))

    def test_combined_candidates_and_a_cached_retake_match_upstream(self) -> None:
        model, batch = self._model_and_batch()
        cache = self.TensorLru(1 << 24)
        for seed in ((11, 12), (21, 22)):
            with self.subTest(seed=seed):
                eager = self._generate(model, batch, seed)
                with self._patched("V2", model, cache), self._patched("V3", model):
                    combined = self._generate(model, batch, seed)
                self.assertTrue(torch.equal(combined[0], eager[0]))
                self.assertTrue(torch.equal(combined[1], eager[1]))
        self.assertGreater(cache.bytes, 0)

    def test_load_skip_gives_the_same_parameters_and_buffers(self) -> None:
        torch.manual_seed(4)
        source = self.support.tiny_model().eval()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tiny.safetensors"
            self.support.roundtrip_checkpoint(source, path)
            loaded = checkpoint_module.load_checkpoint(path)
            eager = checkpoint_module.build_model(loaded)
            with self.load_adapter.skip_overwritten_initialization(checkpoint_module, torch):
                skipped = checkpoint_module.build_model(checkpoint_module.load_checkpoint(path))
        self.assertIs(checkpoint_module.TextToLatentRFDiT.__name__, "TextToLatentRFDiT")
        for kind in ("named_parameters", "named_buffers"):
            left, right = dict(getattr(eager, kind)()), dict(getattr(skipped, kind)())
            self.assertEqual(left.keys(), right.keys())
            for name in left:
                with self.subTest(kind=kind, name=name):
                    self.assertTrue(torch.equal(left[name], right[name]))
                    if kind == "named_parameters":  # independently loaded, so the comparison means something
                        self.assertNotEqual(left[name].data_ptr(), right[name].data_ptr())
        validator = _validator()
        self.assertTrue(validator.same_weights(torch, eager, skipped))
        self.assertFalse(validator.same_weights(torch, eager, eager))  # shared storage proves nothing

    def test_pinned_upstream_sources_are_the_checked_out_engine(self) -> None:
        self.assertIsNone(self.candidates.shape_mismatch(frozenset(self.candidates.CANDIDATES)))
        self.assertTrue(self.load_adapter.v5_sources_verified())


if __name__ == "__main__":
    unittest.main()
