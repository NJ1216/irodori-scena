"""SCENA-owned same-sound acceleration boundary for Irodori-TTS v5.

The candidates (`decisions/SCENA MPS inference adapter.md`, "v5 acceleration
adapter") are switched on per platform by `PROMOTED` only after they passed the
gate there: fixed-seed bit-identical audio, at least 5% median gain and no p95
regression.  Everything else is upstream eager and reports why.
Unknown engines, models, devices and request shapes never use a candidate.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

try:
    from irodori_acceleration_adapter import TensorLru, cache_budget, cuda_cache_budget, physical_memory, reference_identity
    from irodori_cuda_calibration import CalibrationStore, calibrate, calibration_key
    from irodori_cuda_graphs import FP32_MINIMUM_STEPS
    from irodori_v5_candidates import CUDA_ONLY, applied, graph_work_limit, shape_mismatch
except ImportError:
    from server.irodori_acceleration_adapter import (
        TensorLru, cache_budget, cuda_cache_budget, physical_memory, reference_identity,
    )
    from server.irodori_cuda_calibration import CalibrationStore, calibrate, calibration_key
    from server.irodori_cuda_graphs import FP32_MINIMUM_STEPS
    from server.irodori_v5_candidates import CUDA_ONLY, applied, graph_work_limit, shape_mismatch

V5_ENGINE = "2cb61fbec0594815809cb59ed01487b1c7157060"
V5_MODEL = "Aratako/Irodori-TTS-v5-Small@c3d7e80b0a139367c55c366b1b66106fed10ba06"
# One identity for every torchao format of the distribution; the variant decides eligibility.
V5_QUANTIZED_MODEL = "Aratako/Irodori-TTS-v5-Small-Quantized@7d55569c9b1c54fc2713a4cf93e8d7d21187b3f1"
MPS_PROFILE = "scena-v5-mps-v1"
CUDA_PROFILE = "scena-v5-cuda-graph-v1"
EAGER_PROFILE = "upstream-eager"
CALIBRATE_PROFILE = "cuda-calibration"
CUDA_CALIBRATION_VARIANTS = {"pytorch-fp32", "pytorch-w8a16", "pytorch-w4a16"}
NOT_PROMOTED = "v5-candidate-not-promoted"
# Production candidates per platform.  Each one is added only after its measurement
# passed the gate on that platform; the results (2026-12-10) are in the decision note.
# MPS: V2/V3 stayed within noise, only V7 (load time) gained.  CUDA: V1, V2, V3 and V7
# gained; V1 is limited by the work guard in `irodori_v5_candidates`.
PROMOTED: dict[str, frozenset[str]] = {
    "mps": frozenset({"V7"}),
    "cuda": frozenset({"V1", "V2", "V3", "V7"}),
}
_TAG = re.compile(r"\[[^\[\]]*\]|<[^<>]*>")
_CACHES: dict[int, TensorLru] = {}


@dataclass(frozen=True)
class Decision:
    profile: str
    fallback_reason: str | None
    route: str = "unknown"
    candidates: frozenset[str] = field(default_factory=frozenset)
    calibration_key: str | None = None
    # Largest candidates x frames for which V1 records graphs (None: no limit).
    graph_work_limit: int | None = None


def platform_of(device: Any) -> str | None:
    name = str(device)
    return "mps" if name == "mps" or name.startswith("mps:") else "cuda" if name.startswith("cuda") else None


def promoted_candidates(platform: str | None) -> frozenset[str]:
    return PROMOTED.get(platform or "", frozenset())


def _route(request: Any) -> tuple[str, int, bool]:
    schedule = str(getattr(request, "t_schedule_mode", "unknown")).strip().lower()
    steps = int(getattr(request, "num_steps", 0) or 0)
    return schedule, steps, bool(getattr(request, "ref_wav", None) or getattr(request, "ref_wavs", None))


def _route_label(route: tuple[str, int, bool]) -> str:
    return f"{route[0]}-{route[1]}-{'reference' if route[2] else 'no-reference'}"


def unsupported_request(request: Any) -> bool:
    """Shapes the candidates were not verified for: other CFG modes, LoRA and advanced options."""
    if str(getattr(request, "cfg_guidance_mode", "independent")).strip().lower() != "independent":
        return True
    if str(getattr(request, "speaker_uncond_mode", "mask")).strip().lower() != "mask":
        return True
    if getattr(request, "lora_adapter_dir", None) or getattr(request, "ref_embed", None):
        return True
    return any(getattr(request, name, None) is not None for name in ("rescale_k", "rescale_sigma", "speaker_kv_scale"))


def _enabled(platform: str, request: Any, variant_id: str, candidates: Any, graph_min_steps: int) -> frozenset[str]:
    enabled = (promoted_candidates(platform) if candidates is None else frozenset(candidates)) - {"V7"}
    if platform != "cuda":
        enabled -= CUDA_ONLY
    if "V1" in enabled and variant_id == "pytorch-fp32" and _route(request)[1] < graph_min_steps:
        enabled -= {"V1"}
    return enabled


def _cuda_identity(runtime: Any) -> tuple[str, str, str] | None:
    try:
        import torch

        return str(torch.cuda.get_device_name(runtime.model_device)), str(torch.__version__), str(torch.version.cuda)
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        return None


def v5_calibration_key(model_identity: str, variant_id: str, cuda_identity: tuple[str, str, str],
                       candidates: frozenset[str], request: Any) -> str:
    """The v4.1 key plus everything that changes v5's packed shapes and the candidate set."""
    captions = "".join(name for name in ("voice", "style") if str(getattr(request, f"{name}_caption", "") or "").strip())
    tags = "tags" if _TAG.search(str(getattr(request, "text", "") or "")) else "no-tags"
    shim = SimpleNamespace(caption=captions, num_candidates=getattr(request, "num_candidates", 1))
    profile = (f"{V5_ENGINE}|{CUDA_PROFILE}|{'+'.join(sorted(candidates))}|captions-{captions or 'none'}|{tags}"
               f"|{guidance_signature(request)}")
    return calibration_key(model_identity, variant_id, cuda_identity, profile, _route(request), shim)


def guidance_signature(request: Any) -> str:
    """What decides v5's packed CFG branches: which scales guide, whether tags get their own
    branch, the intervals and the sway coefficient.  Scale values only change arithmetic."""
    def number(name: str, default: float) -> float:
        value = getattr(request, name, None)
        return float(default if value is None else value)

    scales = {name: number(f"cfg_scale_{name}", default) for name, default in
              (("text", 3.0), ("speaker", 5.0), ("voice", 3.0), ("style", 5.0), ("tag", 5.0))}
    times = [number(name, default) for name, default in (("cfg_min_t", 0.5), ("cfg_max_t", 1.0),
             ("cfg_min_t_voice", 0.7), ("cfg_min_t_style", 0.7), ("cfg_min_t_tag", 0.7))]
    text = max(0.0, scales["text"])
    tag_branch = scales["tag"] != text or (text > 0 and times[4] > times[0])
    active = "".join(name[0] for name in ("text", "speaker", "voice", "style") if scales[name] > 0)
    return (f"cfg-{active or 'none'}|tag-branch-{int(tag_branch)}|t-{','.join(f'{t:g}' for t in times)}"
            f"|sway-{number('sway_coeff', -1.0):g}")


def _cuda_gate(runtime: Any, model_identity: str, variant_id: str, candidates: frozenset[str], request: Any,
               calibration: CalibrationStore | None) -> tuple[str | None, str | None]:
    """(fallback reason, calibration key still pending) for a production CUDA call."""
    if variant_id not in CUDA_CALIBRATION_VARIANTS:
        return "cuda-variant-unsupported", None
    identity = _cuda_identity(runtime)
    if identity is None:
        return "cuda-runtime-unknown", None
    if calibration is None:
        return "cuda-route-not-promoted", None
    key = v5_calibration_key(model_identity, variant_id, identity, candidates, request)
    status = calibration.status(key)
    if status == "rejected":
        return "cuda-calibration-rejected", None
    return None, (None if status == "promoted" else key)


def select_profile(runtime: Any, engine_commit: str | None, model_identity: str | None, request: Any, *,
                   variant_id: str = "pytorch-fp32", calibration: CalibrationStore | None = None,
                   candidates: Any = None, graph_min_steps: int = FP32_MINIMUM_STEPS) -> Decision:
    """`candidates=None` uses the promotion table and CUDA calibration; a set is a measurement."""
    label = _route_label(_route(request))
    if engine_commit != V5_ENGINE:
        return Decision(EAGER_PROFILE, "unverified-engine", label)
    platform = platform_of(getattr(runtime, "model_device", ""))
    if platform is None:
        return Decision(EAGER_PROFILE, "unsupported-device", label)
    if model_identity != V5_MODEL and not (platform == "cuda" and model_identity == V5_QUANTIZED_MODEL):
        return Decision(EAGER_PROFILE, "unverified-model", label)
    if str(getattr(getattr(runtime, "model_cfg", None), "flow_parameterization", "")) != "rf_velocity":
        return Decision(EAGER_PROFILE, "api-shape-mismatch", label)
    if not bool(getattr(getattr(runtime, "key", None), "codec_deterministic_encode", False)):
        return Decision(EAGER_PROFILE, "nondeterministic-codec", label)
    if unsupported_request(request):
        return Decision(EAGER_PROFILE, "unsupported-request", label)
    enabled = _enabled(platform, request, variant_id, candidates, graph_min_steps)
    if not enabled:
        return Decision(EAGER_PROFILE, NOT_PROMOTED if candidates is None else "no-applicable-candidate", label)
    mismatch = shape_mismatch(enabled)
    if mismatch:
        return Decision(EAGER_PROFILE, f"api-shape-mismatch:{mismatch}", label)
    profile = MPS_PROFILE if platform == "mps" else CUDA_PROFILE
    if platform == "cuda" and candidates is None:
        reason, pending = _cuda_gate(runtime, str(model_identity), variant_id, enabled, request, calibration)
        if reason:
            return Decision(EAGER_PROFILE, reason, label)
        if pending:
            # Calibration verifies every enabled candidate, so it records graphs whatever the work.
            return Decision(CALIBRATE_PROFILE, None, label, enabled, pending)
    limit = graph_work_limit(variant_id, _route(request)[1]) if "V1" in enabled else None
    return Decision(profile, None, label, enabled, graph_work_limit=limit)


def identity(runtime: Any, request: Any, engine_commit: str) -> tuple[Any, ...]:
    """Narrows the V2 cache search; equality itself is decided by comparing the encoder inputs."""
    references = [getattr(request, "ref_wav", None), *(getattr(request, "ref_wavs", None) or [])]
    return (
        engine_commit, repr(getattr(runtime, "key", None)), str(runtime.model_device), str(getattr(runtime, "_model_dtype", "")),
        str(getattr(request, "text", "") or "").strip(),
        str(getattr(request, "voice_caption", "") or "").strip(), str(getattr(request, "style_caption", "") or "").strip(),
        tuple(reference_identity(path) for path in references if path),
        getattr(request, "ref_latent", None), tuple(getattr(request, "ref_latents", None) or ()),
        getattr(request, "ref_normalize_db", None), bool(getattr(request, "ref_ensure_max", False)),
        getattr(request, "max_ref_seconds", None), getattr(request, "max_text_len", None),
        getattr(request, "max_voice_len", None), getattr(request, "max_style_len", None),
        int(getattr(request, "num_candidates", 1) or 1), getattr(request, "seconds", None) is None,
    )


def _cache_limit(runtime: Any) -> int:
    if platform_of(runtime.model_device) == "cuda":
        try:
            import torch

            return cuda_cache_budget(torch, runtime.model_device)
        except ImportError:
            return 0
    return cache_budget(physical_memory())


def worker_cache(runtime: Any) -> TensorLru:
    return _CACHES.setdefault(id(runtime), TensorLru(_cache_limit(runtime)))


def clear_worker_caches() -> None:
    for cache in _CACHES.values():
        cache.clear()
    _CACHES.clear()


def _optimized(runtime: Any, request: Any, engine_commit: str, decision: Decision, stats: dict[str, Any],
               clear_after: bool) -> Any:
    cache = worker_cache(runtime)
    with applied(runtime, request, decision.candidates, cache=cache,
                 base_key=identity(runtime, request, engine_commit), stats=stats,
                 graph_work_limit=decision.graph_work_limit):
        try:
            return runtime.synthesize(request, log_fn=None)
        finally:
            if clear_after:
                cache.clear()


def _calibrate_route(runtime: Any, request: Any, decision: Decision, calibration: CalibrationStore | None,
                     stats: dict[str, Any]) -> tuple[Any, Decision]:
    device = getattr(runtime, "model_device", "")

    def eager() -> Any:
        result = runtime.synthesize(request, log_fn=None)
        # The adapter arm needs room beside the cached blocks of the eager arm.
        release_cuda_headroom(platform_of(device), device, stats)
        return result

    result, outcome = calibrate(eager,
                                lambda: _optimized(runtime, request, V5_ENGINE, decision, stats, True))
    if outcome["status"] != "promoted":
        worker_cache(runtime).clear()
    if outcome["status"] == "deferred":
        # Out of memory inside the adapter: release the allocator cache as the optimized path does.
        _release_allocator(platform_of(getattr(runtime, "model_device", "")), stats)
    if calibration is not None and decision.calibration_key and outcome["status"] != "deferred":
        try:
            calibration.record(decision.calibration_key, **outcome)
        except OSError as error:
            # The audio exists; an unsaved outcome only means this route calibrates again.
            outcome["recordError"] = f"{type(error).__name__}: {error}"[-200:]
    stats["calibration"] = outcome
    return result, Decision(EAGER_PROFILE, f"cuda-calibration-{outcome['status']}", decision.route, decision.candidates)


def _out_of_memory(error: BaseException) -> bool:
    return type(error).__name__ == "OutOfMemoryError" or "out of memory" in str(error).lower()


# Measured on an RTX 4070 Ti (12 GiB): eager runs of differently shaped lines left 10.44 GiB reserved, and the
# first-use calibration then hit the 11.95 GiB ceiling (shared-memory fallback, 25-28 s).  Releasing cached blocks
# whenever free device memory drops below this keeps reserved memory at 5.5-5.9 GiB for +0.4% to +3% time.
CUDA_HEADROOM_BYTES = 2 * 1024**3


def release_cuda_headroom(platform: str | None, device: Any = None, stats: dict[str, Any] | None = None) -> bool:
    """Return the allocator's unused cached blocks when free CUDA memory is low; never raises.

    Changes no computation.  CUDA only; torch stays imported lazily.
    """
    if platform != "cuda":
        return False
    try:
        import torch

        free_bytes = int(torch.cuda.mem_get_info(device)[0])
        if free_bytes >= CUDA_HEADROOM_BYTES:
            return False
        torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001 - a memory check must never fail the request.
        return False
    if stats is not None:
        stats["cudaCacheReleased"] = True
    return True


def _release_allocator(platform: str | None, stats: dict[str, Any]) -> None:
    try:
        import torch

        if platform == "cuda":
            torch.cuda.empty_cache()
        elif platform == "mps":
            torch.mps.empty_cache()
        stats["allocatorCacheCleared"] = True
    except (ImportError, AttributeError, RuntimeError):
        pass


def run(runtime: Any, request: Any, *, engine_commit: str | None, model_identity: str | None, prepare: bool = False,
        variant_id: str = "pytorch-fp32", calibration: CalibrationStore | None = None, candidates: Any = None,
        graph_min_steps: int = FP32_MINIMUM_STEPS) -> tuple[Any, dict[str, Any]]:
    """Synthesize through the verified boundary and report the path actually used.

    An optimized-path failure clears the adapter cache (and the allocator cache on
    out-of-memory) and makes exactly one upstream eager attempt; the caller saves WAVs
    only after this returns.
    """
    decision = select_profile(runtime, engine_commit, model_identity, request, variant_id=variant_id,
                              calibration=calibration, candidates=candidates, graph_min_steps=graph_min_steps)
    started = time.perf_counter()
    stats: dict[str, Any] = {"device": str(getattr(runtime, "model_device", ""))}
    platform = platform_of(stats["device"])
    _reset_cuda_peak(runtime, platform)
    result, out_of_memory = None, False
    try:
        if decision.profile == EAGER_PROFILE:
            result = runtime.synthesize(request, log_fn=None)
        elif decision.profile == CALIBRATE_PROFILE:
            result, decision = _calibrate_route(runtime, request, decision, calibration, stats)
        else:
            result = _optimized(runtime, request, str(engine_commit), decision, stats, prepare)
    except Exception as error:
        if decision.profile in {EAGER_PROFILE, CALIBRATE_PROFILE}:
            raise
        worker_cache(runtime).clear()
        out_of_memory = _out_of_memory(error)
        # Counters of the failed attempt must not read as if the candidates produced this result.
        stats["failedAttempt"] = {name: stats.pop(name) for name in list(stats) if name != "device"}
        stats["fallbackDetail"] = f"{type(error).__name__}: {error}"[-500:]
    if result is None:
        # Outside the handler, so the traceback does not keep a half-recorded graph alive.
        if out_of_memory:
            _release_allocator(platform, stats)
        result = runtime.synthesize(request, log_fn=None)
        decision = Decision(EAGER_PROFILE, "optimized-path-failed", decision.route)
    timings = {name: round(seconds * 1000, 3) for name, seconds in result.stage_timings}
    timings["workerTotal"] = round((time.perf_counter() - started) * 1000, 3)
    return result, {
        "optimizationProfile": decision.profile,
        "route": decision.route,
        "fallbackReason": decision.fallback_reason,
        # The candidates that ran: V1 drops out when its work guard skipped the graphs.
        "v5Candidates": sorted(decision.candidates - ({"V1"} if "graphSkipped" in stats else set())),
        "stageTimingsMs": timings,
        "optimizationStats": stats,
        "peakVramBytes": _cuda_peak(runtime, platform),
    }


def calibration_needed(runtime: Any, request: Any, *, engine_commit: str | None, model_identity: str | None,
                       variant_id: str, calibration: CalibrationStore | None) -> bool:
    """True when this route has no recorded calibration outcome and would calibrate now."""
    decision = select_profile(runtime, engine_commit, model_identity, request, variant_id=variant_id, calibration=calibration)
    return decision.profile == CALIBRATE_PROFILE


def _reset_cuda_peak(runtime: Any, platform: str | None) -> None:
    if platform != "cuda":
        return
    try:
        import torch

        torch.cuda.reset_peak_memory_stats(runtime.model_device)
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        pass


def _cuda_peak(runtime: Any, platform: str | None) -> int | None:
    if platform != "cuda":
        return None
    try:
        import torch

        return int(torch.cuda.max_memory_allocated(runtime.model_device))
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError):
        return None
