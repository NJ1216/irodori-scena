"""Measure the v5 acceleration candidates against upstream eager in one loaded runtime.

Runs inside the v5 engine's Python on MPS or CUDA.  For every route it runs one discarded
warm-up pair and then alternating (ABBA) pairs of upstream eager (A) and the candidate set
(B) with a fixed seed, synchronizing the device around each timing, and checks that every
candidate's final audio is bit-identical (`torch.equal`).  Results go only to --output
(JSON) and the text table next to it; nothing is written into the repository.

    python tools/validate_v5_adapter.py --device mps --candidates V2,V3 --output /tmp/v5.json
    python tools/validate_v5_adapter.py --device cuda --each --pairs 10 --output C:/temp/v5.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
sys.path.insert(0, str(ROOT / "tools"))

import validate_v5_cases as cases  # noqa: E402
from irodori_v5_acceleration import V5_ENGINE, V5_MODEL  # noqa: E402

CODEC_REVISION = "47376ee24834d7a05a48ebabfe3cde29b3c5e214"
MODEL_REVISION = V5_MODEL.rsplit("@", 1)[1]


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    data = ROOT / "scena-data" / "tts"
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--engine", type=Path, default=data / "engines" / V5_ENGINE)
    parser.add_argument("--checkpoint", type=Path, default=data / "models" / MODEL_REVISION / "model.safetensors")
    parser.add_argument("--codec", type=Path, default=data / "codecs" / CODEC_REVISION / "weights.pth")
    parser.add_argument("--device", choices=("mps", "cuda"), required=True)
    parser.add_argument("--precision", choices=("fp32", "bf16"), default="fp32",
                        help="bf16 for the torchao quantized checkpoints, as the worker loads them")
    parser.add_argument("--variant", default="pytorch-fp32", help="SCENA variant id (graphs rule, CUDA calibration)")
    parser.add_argument("--model-identity", default=V5_MODEL)
    parser.add_argument("--reference", type=Path, help="reference WAV for condition (iii); skipped without it")
    parser.add_argument("--pairs", type=int, default=10)
    parser.add_argument("--routes", default="", help="comma-separated fnmatch patterns, e.g. 'style-sway16-*'")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--candidates", help="comma-separated set measured together, e.g. V1,V2,V3")
    group.add_argument("--each", action="store_true", help="each candidate alone, then the passing ones combined")
    group.add_argument("--load-only", action="store_true", help="only the V7 load check")
    parser.add_argument("--graph-min-steps", type=int, default=16, help="FP32 steps below which V1 is not used")
    parser.add_argument("--keep-cache", action="store_true", help="keep the V2 cache between runs (retake timing)")
    parser.add_argument("--load-check", action="store_true", help="also time and compare V7 model construction")
    parser.add_argument("--output", type=Path, required=True, help="JSON result path outside the repository")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output == ROOT or ROOT in output.parents:
        parser.error("--output must be outside the repository")
    return args


class Device:
    def __init__(self, torch: Any, name: str) -> None:
        self.torch, self.name = torch, name

    def synchronize(self) -> None:
        (self.torch.cuda if self.name == "cuda" else self.torch.mps).synchronize()

    def reset_peak(self) -> None:
        if self.name == "cuda":
            self.torch.cuda.reset_peak_memory_stats()

    def memory(self) -> int:
        """CUDA: peak allocated since reset.  MPS: driver memory after the run (no peak counter)."""
        if self.name == "cuda":
            return int(self.torch.cuda.max_memory_allocated())
        return int(self.torch.mps.driver_allocated_memory())


class LatentProbe:
    """Records what the sampler returned, to name the first stage that differs."""

    def __init__(self, runtime_module: Any) -> None:
        self.module, self.upstream, self.latents = runtime_module, runtime_module.generate_latents, None

    def __enter__(self) -> LatentProbe:
        def generate(*args: Any, **kwargs: Any) -> Any:
            value = self.upstream(*args, **kwargs)
            self.latents = value.detach().to("cpu").clone()
            return value

        self.module.generate_latents = generate
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.module.generate_latents = self.upstream


NOT_APPLICABLE = "no-applicable-candidate"
CANDIDATE_PROFILES = {"scena-v5-mps-v1", "scena-v5-cuda-graph-v1"}


def fallback_reason(report: dict[str, Any]) -> str | None:
    """Why a candidate run did not execute the candidates (None when it did)."""
    if report.get("optimizationProfile") in CANDIDATE_PROFILES and not report.get("fallbackReason"):
        return None
    return str(report.get("fallbackReason") or report.get("optimizationProfile") or "missing-report")


def same_audio(torch: Any, left: Any, right: Any) -> bool:
    return len(left.audios) == len(right.audios) and all(
        a.shape == b.shape and torch.equal(a.cpu(), b.cpu()) for a, b in zip(left.audios, right.audios))


class Bench:
    def __init__(self, args: argparse.Namespace, torch: Any, runtime: Any, adapter: Any, runtime_module: Any) -> None:
        self.args, self.torch, self.runtime, self.adapter = args, torch, runtime, adapter
        self.runtime_module, self.device = runtime_module, Device(torch, args.device)

    def timed(self, request: Any, candidates: frozenset[str] | None) -> tuple[Any, float, int, dict[str, Any]]:
        if candidates and not self.args.keep_cache:
            self.adapter.clear_worker_caches()
        self.device.synchronize()
        self.device.reset_peak()
        started = time.perf_counter()
        if candidates is None:
            result, report = self.runtime.synthesize(request, log_fn=None), {}
        else:
            result, report = self.adapter.run(
                self.runtime, request, engine_commit=V5_ENGINE, model_identity=self.args.model_identity,
                variant_id=self.args.variant, candidates=candidates, graph_min_steps=self.args.graph_min_steps)
        self.device.synchronize()
        return result, time.perf_counter() - started, self.device.memory(), report

    def first_difference(self, request: Any, candidates: frozenset[str]) -> tuple[bool, str | None, dict[str, Any]]:
        with LatentProbe(self.runtime_module) as probe:
            eager, *_ = self.timed(request, None)
            eager_latents = probe.latents
            candidate, _seconds, _memory, report = self.timed(request, candidates)
            candidate_latents = probe.latents
        if same_audio(self.torch, eager, candidate):
            return True, None, report
        if eager_latents is None or candidate_latents is None or eager_latents.shape != candidate_latents.shape:
            return False, "duration", report
        return False, "audio-after-sampling" if self.torch.equal(eager_latents, candidate_latents) else "latents", report

    def request(self, route: Any) -> Any:
        from irodori_tts.inference_runtime import SamplingRequest
        from irodori_v5_worker import build_sampling_kwargs

        return SamplingRequest(**build_sampling_kwargs(route.request))

    def route(self, route: Any, candidates: frozenset[str]) -> dict[str, Any]:
        request = self.request(route)
        identical, difference, report = self.first_difference(request, candidates)
        if fallback_reason(report) == NOT_APPLICABLE:
            # The requested set does not apply here (for example V1 for FP32 below the step minimum).
            return {"route": route.id, "notApplicable": True, "fallbackReason": NOT_APPLICABLE}
        fallbacks = [reason for reason in (fallback_reason(report),) if reason]
        if fallbacks:
            return {"route": route.id, "bitIdentical": False, "fallbackReason": fallbacks[0], "fallbackRuns": 1}
        reference, samples = None, {"A": [], "B": []}
        stages: dict[str, list[Any]] = {"A": [], "B": []}
        memory: dict[str, int] = {"A": 0, "B": 0}
        eager_stable, candidate_report = True, report
        for pair in range(self.args.pairs):
            for side in ("AB" if pair % 2 == 0 else "BA"):
                result, seconds, used, report = self.timed(request, None if side == "A" else candidates)
                samples[side].append(seconds)
                stages[side].append(result.stage_timings)
                memory[side] = max(memory[side], used)
                if side == "A":
                    eager_stable = eager_stable and (reference is None or same_audio(self.torch, reference, result))
                    reference = reference or result
                else:
                    candidate_report = report
                    reason = fallback_reason(report)
                    if reason:
                        fallbacks.append(reason)
                    identical = identical and not reason and (reference is None or same_audio(self.torch, reference, result))
        return {
            "route": route.id, **cases.summarize(samples["A"], samples["B"]), "bitIdentical": identical,
            "firstDifference": difference, "eagerDeterministic": eager_stable,
            "fallbackRuns": len(fallbacks), "fallbackReason": fallbacks[0] if fallbacks else None,
            "appliedCandidates": candidate_report.get("v5Candidates"),
            "stageMeansMs": {"eager": cases.stage_means(stages["A"]), "candidate": cases.stage_means(stages["B"])},
            "peakMemoryBytes": {"eager": memory["A"], "candidate": memory["B"]},
            "lastStats": candidate_report.get("optimizationStats"),
        }

    def measure(self, candidates: frozenset[str], routes: list[Any]) -> dict[str, Any]:
        results = []
        for route in routes:
            print(f"[{'+'.join(sorted(candidates))}] {route.id}", file=sys.stderr, flush=True)
            results.append(self.route(route, candidates))
        applicable = [item for item in results if not item.get("notApplicable")]
        measured = [item for item in applicable if "medianGainPct" in item]
        return {
            "candidates": sorted(candidates), "routes": results,
            # A route whose candidate run fell back to eager counts as failed, never as identical.
            "allBitIdentical": bool(applicable) and all(
                item.get("bitIdentical") and not item.get("fallbackRuns") for item in applicable),
            "medianOfRouteGainsPct": statistics.median([item["medianGainPct"] for item in measured]) if measured else None,
            "routesPassingGate": sum(cases.passes_gate(item) for item in measured),
        }


def plain_parts(tensor: Any) -> list[Any]:
    """The plain tensors behind a value; torchao quantized tensors are flattened into theirs."""
    flatten = getattr(tensor, "__tensor_flatten__", None)
    if flatten is None:
        return [tensor]
    names, _context = flatten()
    return [part for name in names for part in plain_parts(getattr(tensor, name))]


def same_weights(torch: Any, left_model: Any, right_model: Any) -> bool:
    """Every parameter and buffer equal, and no parameter storage shared between the two models."""
    for kind in ("named_parameters", "named_buffers"):
        left, right = dict(getattr(left_model, kind)()), dict(getattr(right_model, kind)())
        if left.keys() != right.keys():
            return False
        for name, tensor in left.items():
            ours, theirs = plain_parts(tensor), plain_parts(right[name])
            if len(ours) != len(theirs):
                return False
            for a, b in zip(ours, theirs):
                if kind == "named_parameters" and a.numel() and a.data_ptr() == b.data_ptr():
                    return False
                if a.dtype != b.dtype or not torch.equal(a, b):
                    return False
    return True


def load_check(torch: Any, checkpoint: Path, pairs: int) -> dict[str, Any]:
    """V7: construction time with and without skipped initialization, and identical weights."""
    import irodori_tts.checkpoint as checkpoint_module
    from irodori_load_adapter import skip_overwritten_initialization

    timings: dict[str, list[float]] = {"eager": [], "skip": []}
    identical = True
    for pair in range(max(1, pairs)):
        models = {}
        for side in (("eager", "skip") if pair % 2 == 0 else ("skip", "eager")):
            # Each side loads its own copy: load_state_dict(assign=True) would otherwise make both
            # models share the same parameter tensors and the comparison would prove nothing.
            loaded = checkpoint_module.load_checkpoint(checkpoint)
            started = time.perf_counter()
            if side == "skip":
                with skip_overwritten_initialization(checkpoint_module, torch):
                    models[side] = checkpoint_module.build_model(loaded)
            else:
                models[side] = checkpoint_module.build_model(loaded)
            timings[side].append(time.perf_counter() - started)
        identical = identical and same_weights(torch, models["eager"], models["skip"])
        del models, loaded
    return {"candidates": ["V7"], "constructionIdentical": identical,
            **cases.summarize(timings["eager"], timings["skip"])}


def main(argv: list[str] | None = None) -> None:
    args = arguments(argv)
    sys.path.insert(0, str(args.engine.resolve()))
    import torch

    import irodori_tts.inference_runtime as runtime_module
    import irodori_v5_acceleration as adapter
    from irodori_tts.inference_runtime import InferenceRuntime, RuntimeKey

    payload: dict[str, Any] = {"engine": V5_ENGINE, "modelIdentity": args.model_identity, "device": args.device,
                               "precision": args.precision, "variant": args.variant, "pairs": args.pairs,
                               "seed": cases.SEED, "keepCache": args.keep_cache, "torch": str(torch.__version__),
                               "results": []}
    if args.load_check or args.load_only:
        payload["loadCheck"] = load_check(torch, args.checkpoint, args.pairs)
    if not args.load_only:
        runtime = InferenceRuntime.from_key(RuntimeKey(
            checkpoint=str(args.checkpoint), model_device=args.device, codec_repo=str(args.codec),
            model_precision=args.precision, codec_device=args.device, codec_precision="fp32"))
        if args.device == "cuda":
            payload["gpu"] = torch.cuda.get_device_name(0)
        bench = Bench(args, torch, runtime, adapter, runtime_module)
        selected = cases.routes(str(args.reference) if args.reference else None,
                                [item for item in args.routes.split(",") if item] or None)
        if args.each:
            applicable = ["V1"] if args.device == "cuda" else []
            for candidate in applicable + ["V2", "V3"]:
                payload["results"].append(bench.measure(frozenset({candidate}), selected))
            passing = [item["candidates"][0] for item in payload["results"]
                       if item["allBitIdentical"] and (item["medianOfRouteGainsPct"] or 0) > 0]
            if len(passing) > 1:
                payload["results"].append(bench.measure(frozenset(passing), selected))
        else:
            payload["results"].append(bench.measure(frozenset(args.candidates.split(",")), selected))
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    text = cases.table(payload["results"])
    if "loadCheck" in payload:
        text += f"\nV7 load: {json.dumps(payload['loadCheck'])}"
    output.with_suffix(".txt").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
