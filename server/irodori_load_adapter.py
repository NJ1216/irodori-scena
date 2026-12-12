"""Skip overwritten random parameter initialization for verified runtimes.

v4.1: one verified Windows CUDA runtime.  v5 (candidate V7): the verified engine
and catalogued models on MPS and CUDA, enabled per platform by the v5 promotion
table.  Upstream v5 `build_model` loads the checkpoint with a strict
`load_state_dict(assign=True)`, which replaces every parameter and persistent
buffer; its non-persistent buffers are deterministic (token-id tables and an empty
rotary cache), so the skipped random values are never observable.
"""
from __future__ import annotations

import sys
from contextlib import contextmanager, nullcontext
from typing import Any, Iterator

ENGINE = "8224dafb46d0aba89209a8f905f1cb7e3299d9c1"
MODEL = "Aratako/Irodori-TTS-v4.1-Small@2b28324dc263ed5e6638b3cf3dd94c82ead07b4b"
V5_ENGINE = "2cb61fbec0594815809cb59ed01487b1c7157060"
V5_MODEL = "Aratako/Irodori-TTS-v5-Small@c3d7e80b0a139367c55c366b1b66106fed10ba06"
V5_QUANTIZED_MODEL = "Aratako/Irodori-TTS-v5-Small-Quantized@7d55569c9b1c54fc2713a4cf93e8d7d21187b3f1"
V5_MODELS = {V5_MODEL, V5_QUANTIZED_MODEL}
# torchao formats of the quantized distribution whose V7 load check (independently loaded
# copies, identical weights) has passed on CUDA (RTX 4070 Ti, 2026-12-10: W8A16 2210 -> 219 ms,
# W4A16 2224 -> 223 ms).  Other formats keep V7 off; the FP32 model passed on MPS and CUDA.
V5_VERIFIED_QUANTIZED_VARIANTS: frozenset[str] = frozenset({"pytorch-w8a16", "pytorch-w4a16"})
_RANDOM_INITIALIZERS = (
    "kaiming_uniform_", "kaiming_normal_", "xavier_uniform_", "xavier_normal_",
    "trunc_normal_", "normal_", "uniform_", "orthogonal_",
)


def eligible(*, engine_commit: str | None, model_identity: str | None, device: str) -> bool:
    return sys.platform == "win32" and engine_commit == ENGINE and model_identity == MODEL and device == "cuda"


def v5_eligible(*, engine_commit: str | None, model_identity: str | None, device: str, enabled: bool,
                variant_id: str = "pytorch-fp32") -> bool:
    """V7 for v5: only when promoted for the platform and the engine/model pair is verified.

    The quantized distribution is eligible on CUDA only, and only for a verified format.
    """
    if not enabled or engine_commit != V5_ENGINE or not (device == "mps" or device.startswith("cuda")):
        return False
    if model_identity == V5_MODEL:
        return True
    return (model_identity == V5_QUANTIZED_MODEL and device.startswith("cuda")
            and variant_id in V5_VERIFIED_QUANTIZED_VARIANTS)


def v5_sources_verified() -> bool:
    """The engine modules construction reaches still hash to the pinned sources (not only the git HEAD)."""
    try:
        from irodori_v5_candidates import shape_mismatch
    except ImportError:
        from server.irodori_v5_candidates import shape_mismatch
    return shape_mismatch(frozenset({"V7"})) is None


def get_runtime(*, upstream: Any, torch: Any, get_cached: Any, key: Any,
                engine_commit: str | None, model_identity: str | None, device: str) -> Any:
    if eligible(engine_commit=engine_commit, model_identity=model_identity, device=device):
        with skip_overwritten_initialization(upstream, torch):
            return get_cached(key)
    return get_cached(key)


def v5_load_scope(*, checkpoint_module: Any, torch: Any, engine_commit: str | None, model_identity: str | None,
                  device: str, enabled: bool, variant_id: str = "pytorch-fp32") -> Any:
    """A context for `InferenceRuntime.from_key`; patches `irodori_tts.checkpoint`'s constructor when eligible.

    `irodori_tts.checkpoint` (and the modules it imports) must already be imported for the source check.
    """
    if v5_eligible(engine_commit=engine_commit, model_identity=model_identity, device=device,
                   enabled=enabled, variant_id=variant_id) and v5_sources_verified():
        return skip_overwritten_initialization(checkpoint_module, torch)
    return nullcontext()


@contextmanager
def skip_overwritten_initialization(upstream: Any, torch: Any) -> Iterator[None]:
    """Scope the patch to model construction; strict upstream state loading follows it."""
    constructor = upstream.TextToLatentRFDiT
    originals = {name: getattr(torch.nn.init, name) for name in _RANDOM_INITIALIZERS}

    def construct(*args: Any, **kwargs: Any) -> Any:
        try:
            for name in _RANDOM_INITIALIZERS:
                setattr(torch.nn.init, name, lambda tensor, *a, **kw: tensor)
            return constructor(*args, **kwargs)
        finally:
            for name, original in originals.items():
                setattr(torch.nn.init, name, original)

    upstream.TextToLatentRFDiT = construct
    try:
        yield
    finally:
        upstream.TextToLatentRFDiT = constructor
        for name, original in originals.items():
            setattr(torch.nn.init, name, original)
