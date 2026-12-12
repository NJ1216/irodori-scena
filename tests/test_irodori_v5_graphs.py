"""V1 (per-generation CUDA Graph replay) for v5, with fake CUDA objects: recording, restore and the work guard."""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import contextlib
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from server import irodori_v5_candidates as candidates


class _Cuda:
    def __init__(self):
        self.recorded = self.pools = 0

    def graph_pool_handle(self):
        self.pools += 1
        return "pool"

    def Stream(self):  # noqa: N802 - mirrors torch.cuda.Stream
        return SimpleNamespace(wait_stream=lambda _other: None)

    def current_stream(self):
        return SimpleNamespace(wait_stream=lambda _other: None)

    def stream(self, _stream):
        return contextlib.nullcontext()

    def CUDAGraph(self):  # noqa: N802 - mirrors torch.cuda.CUDAGraph
        self.recorded += 1
        return SimpleNamespace(replay=lambda: None)

    def graph(self, _graph, pool=None):
        return contextlib.nullcontext()


class _Static:
    shape, dtype = (2, 3), "float32"

    def clone(self):
        return _Static()

    def copy_(self, _other):
        return self


class GraphTests(unittest.TestCase):
    def test_velocity_records_once_per_packed_inputs_and_is_restored(self) -> None:
        engine = types.ModuleType("fake_v5_model")
        engine.get_timestep_embedding = lambda timestep, dim: timestep

        class Model:
            def velocity(self, x_t, t, conditions, latent_mask, delta_t=None, context_kv=None):
                return ("eager", delta_t)

        Model.__module__ = engine.__name__
        torch = SimpleNamespace(cuda=_Cuda())
        model, stats = Model(), {}
        bundle, mask, kv = object(), object(), [object()]
        with patch.dict(sys.modules, {engine.__name__: engine}):
            with candidates._graph_velocity(torch, model, stats):
                for _ in range(3):
                    model.velocity(_Static(), _Static(), bundle, mask, context_kv=kv)
                self.assertEqual(model.velocity(_Static(), _Static(), bundle, mask, delta_t=1, context_kv=kv),
                                 ("eager", 1))
                self.assertIsNot(engine.get_timestep_embedding.__name__, "<lambda>")
            self.assertEqual(torch.cuda.recorded, 1)
            self.assertEqual(stats["cudaGraphs"], 1)
            self.assertNotIn("velocity", model.__dict__)
            self.assertEqual(engine.get_timestep_embedding.__name__, "<lambda>")

    def test_large_work_runs_every_step_upstream_and_records_nothing(self) -> None:
        engine = types.ModuleType("fake_v5_model")
        engine.get_timestep_embedding = lambda timestep, dim: timestep

        class Model:
            def velocity(self, x_t, t, conditions, latent_mask, delta_t=None, context_kv=None):
                return "eager"

        Model.__module__ = engine.__name__
        kv = [object()]
        for limit, recorded in ((5, 0), (6, 1), (None, 1)):
            with self.subTest(limit=limit):
                torch, model, stats = SimpleNamespace(cuda=_Cuda()), Model(), {}
                with patch.dict(sys.modules, {engine.__name__: engine}):
                    # Two candidates x 3 frames (_Static is (2, 3)) = work 6.
                    with candidates._graph_velocity(torch, model, stats, work_limit=limit, num_candidates=2):
                        bundle, mask = object(), object()
                        results = [model.velocity(_Static(), _Static(), bundle, mask, context_kv=kv) for _ in range(3)]
                self.assertEqual((torch.cuda.recorded, torch.cuda.pools), (recorded, recorded))
                self.assertEqual(engine.get_timestep_embedding.__name__, "<lambda>")
                self.assertNotIn("velocity", model.__dict__)
                if recorded:
                    self.assertNotIn("graphSkipped", stats)
                else:
                    self.assertEqual(results, ["eager"] * 3)
                    self.assertEqual((stats["graphSkipped"], stats["graphWork"], stats["cudaGraphs"]),
                                     ("work-too-large", 6, 0))

    def test_skipped_generation_keeps_v2_v3_and_the_upstream_embedding(self) -> None:
        engine = types.ModuleType("fake_v5_model")
        upstream_embedding = engine.get_timestep_embedding = lambda timestep, dim: timestep
        seen = []

        class Model:
            def velocity(self, x_t, t, conditions, latent_mask, delta_t=None, context_kv=None):
                seen.append((engine.get_timestep_embedding is upstream_embedding, list(active)))
                return "eager"

        Model.__module__ = engine.__name__
        active = []

        def tracked(name):
            @contextlib.contextmanager
            def install(*_args, **_kwargs):
                active.append(name)
                try:
                    yield
                finally:
                    active.remove(name)
            return install

        fake_torch = SimpleNamespace(cuda=_Cuda())
        model, stats = Model(), {}
        runtime = SimpleNamespace(model=model)
        request = SimpleNamespace(num_candidates=2, original_text=None, continuation_wav=None, continuation_latent=None)
        with patch.dict(sys.modules, {engine.__name__: engine, "torch": fake_torch}), \
                patch.object(candidates, "shared_conditions", tracked("V2")), \
                patch.object(candidates, "patched_attention", tracked("V3")):
            with candidates.applied(runtime, request, frozenset({"V1", "V2", "V3"}), cache=None, base_key=(),
                                    stats=stats, graph_work_limit=5):
                for _ in range(2):
                    model.velocity(_Static(), _Static(), object(), object(), context_kv=[object()])
        self.assertEqual(seen, [(True, ["V2", "V3"])] * 2)
        self.assertEqual((stats["graphSkipped"], fake_torch.cuda.pools, fake_torch.cuda.recorded), ("work-too-large", 0, 0))
        self.assertEqual((active, engine.get_timestep_embedding), ([], upstream_embedding))
        self.assertNotIn("velocity", model.__dict__)


if __name__ == "__main__":
    unittest.main()
