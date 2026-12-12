"""The promoted same-sound v5 acceleration candidates V1-V3 as call-scoped patches.

Each candidate replaces one upstream step with code that runs the same
operations on the same inputs (see `decisions/SCENA MPS inference adapter.md`,
"v5 acceleration adapter").  `applied` installs the enabled ones for exactly one
`runtime.synthesize` call and restores every original in `finally`.
V7 (model loading) lives in `irodori_load_adapter`.  V4-V6 were measured and
rejected on 2026-12-10 (no gain; V6 also added VRAM), so their code is gone.
"""

from __future__ import annotations

import hashlib
import inspect
import sys
from contextlib import ExitStack, contextmanager
from typing import Any, Callable, Iterator

try:
    from irodori_cuda_graphs import step_graphs
    from irodori_v5_attention import patched_attention
    from irodori_v5_conditions import shared_conditions
except ImportError:
    from server.irodori_cuda_graphs import step_graphs
    from server.irodori_v5_attention import patched_attention
    from server.irodori_v5_conditions import shared_conditions

CANDIDATES = ("V1", "V2", "V3", "V7")
CUDA_ONLY = frozenset({"V1"})

# V1 guard.  Graph replay removes per-kernel launch cost, which stops paying once one RF
# forward already carries much work.  Measured on an RTX 4070 Ti (2026-12-10, torch
# 2.10.0+cu128, seed 19451217, 10 ABBA pairs; `decisions/SCENA MPS inference adapter.md`).
# Work is candidates x target latent frames (25 frames per second).  FP32 Sway 16, V1 alone:
# medium-c1 (1 x 195) +13.4%, medium-c2 (2 x 195 = 390) -1.3%, long-c1 (499) -3.2%,
# long-c2 (998) -9.6%, so the limit lies between 195 and 390.  Quantized, V1+V2+V3 (V1 alone
# was not measured there): W4A16 long-c1 (499) +5.9%, long-c2 (998) -5.9%, so between 499
# and 998.  Below 16 steps graph capture costs relatively more: the final quantized run at
# Sway 8 gained on short lines (56/72 frames; W4A16 +12..+25%) but lost on medium and long
# ones (195-535 frames; W8A16 reference-medium -11.2%, voice-medium -9.8%; W4A16
# reference-long -10.8%, style-long -8.3%), so the limit there lies between 72 and 195.
# At 40 steps graphs gained on every measured route (one candidate only).
# Known limit: the measure ignores how many CFG branches are packed per forward.
GRAPH_GUARD_STEPS = 40
GRAPH_WORK_LIMIT_FP32 = 300
GRAPH_WORK_LIMIT_QUANTIZED = 750
GRAPH_WORK_LIMIT_QUANTIZED_FEW_STEPS = 120
GRAPH_FEW_STEPS = 16
GRAPH_SKIPPED = "work-too-large"

# sha256 prefixes of the upstream sources each candidate replicates or relies on
# (engine 2cb61fb).  A different source means the candidate's equivalence argument
# no longer holds, so the call runs upstream eager instead.
_SOURCES = {
    "model.JointAttention.forward": "5a59ed3ec6d60500",
    "layers.rotary": "1784a4b76410ebf2",
    "layers.half_rotary": "376b99f2e9b79744",
    "model.TextToLatentRFDiT.velocity": "ce48fc7bce914707",
    "layers.get_timestep_embedding": "45db689e8ac3f92c",
    "model.TextToLatentRFDiT.encode_conditions": "05d13e672bd77e5e",
    "model.TextToLatentRFDiT.duration_from_batch": "b2f4e05658c71719",
    "model.TextToLatentRFDiT.duration_log_frames": "1dd68ff8f73a6b20",
    "generation.generate_latents": "6270ac39e185d93d",
    "inference_runtime.InferenceRuntime._predicted_target_length": "387375bed557d659",
    "checkpoint.build_model": "745adab2004a54cc",
    # V7 skips random initializers during construction.  Its argument (strict loading replaces
    # every parameter and persistent buffer; the other buffers are deterministic) covers every
    # constructor reached from build_model, so the whole defining modules are pinned.
    "checkpoint": "fb3358441a7b6211",
    "model": "eacaca4ec3190139",
    "encoders": "ca530b024260ec37",
    "duration_predictor": "9885b07fe2e1a610",
    "layers": "e65777eefd49bcf1",
    "config": "83e1a61db76987e4",
}
REQUIRED_SOURCES = {
    "V1": ("model.TextToLatentRFDiT.velocity", "layers.get_timestep_embedding"),
    "V2": ("model.TextToLatentRFDiT.encode_conditions", "model.TextToLatentRFDiT.duration_from_batch",
           "model.TextToLatentRFDiT.duration_log_frames", "generation.generate_latents",
           "inference_runtime.InferenceRuntime._predicted_target_length"),
    "V3": ("model.JointAttention.forward", "layers.rotary", "layers.half_rotary"),
    "V7": ("checkpoint.build_model", "checkpoint", "model", "encoders", "duration_predictor", "layers", "config"),
}


def source_digest(function: Any) -> str | None:
    try:
        source = inspect.getsource(inspect.unwrap(function))
    except (OSError, TypeError):
        return None
    return hashlib.sha256(source.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:16]


def _resolve(name: str) -> Any:
    """`module.attribute...` of the loaded engine, or the module itself for a bare module name."""
    module_name, *attributes = name.split(".")
    value: Any = sys.modules.get(f"irodori_tts.{module_name}")
    for attribute in attributes:
        value = getattr(value, attribute, None)
    return value


def shape_mismatch(candidates: frozenset[str], resolve: Callable[[str], Any] = _resolve) -> str | None:
    """The first enabled candidate whose upstream source differs from the verified one."""
    for candidate in sorted(candidates):
        for name in REQUIRED_SOURCES.get(candidate, ()):
            target = resolve(name)
            if target is None or source_digest(target) != _SOURCES[name]:
                return candidate
    return None


def graph_work_limit(variant_id: str, steps: int) -> int | None:
    """The largest candidates x frames for which V1 records graphs; None means no limit."""
    if steps >= GRAPH_GUARD_STEPS:
        return None
    if variant_id == "pytorch-fp32":
        # FP32 below 16 steps never records graphs (`FP32_MINIMUM_STEPS`).
        return GRAPH_WORK_LIMIT_FP32
    return GRAPH_WORK_LIMIT_QUANTIZED_FEW_STEPS if steps < GRAPH_FEW_STEPS else GRAPH_WORK_LIMIT_QUANTIZED


@contextmanager
def _graph_velocity(torch: Any, model: Any, stats: dict[str, Any], *, work_limit: int | None = None,
                    num_candidates: int = 1) -> Iterator[None]:
    """V1: replay one recorded CUDA Graph per packed RF forward for this generation.

    The first RF forward decides once for the generation: above `work_limit` every step
    runs the upstream forward and nothing is recorded (`graphSkipped` in the stats).  The
    graph pool and the cached timestep embedding are installed only when graphs will be
    recorded, so a skipped generation runs exactly the upstream forward.
    """
    original = model.velocity
    state: dict[str, Any] = {}
    with ExitStack() as stack:

        def velocity(x_t: Any, t: Any, conditions: Any, latent_mask: Any, delta_t: Any = None,
                     context_kv: Any = None) -> Any:
            if delta_t is not None or context_kv is None:
                return original(x_t, t, conditions, latent_mask, delta_t=delta_t, context_kv=context_kv)
            if "skip" not in state:
                work = max(1, num_candidates) * int(x_t.shape[1])
                state["skip"] = work_limit is not None and work > work_limit
                if state["skip"]:
                    stats.update(graphSkipped=GRAPH_SKIPPED, graphWork=work, graphWorkLimit=work_limit)
                else:
                    state["graphs"] = stack.enter_context(step_graphs(torch, model, original))
            if state["skip"]:
                return original(x_t, t, conditions, latent_mask, delta_t=delta_t, context_kv=context_kv)
            return state["graphs"](x_t=x_t, t=t, conditions=conditions, latent_mask=latent_mask, context_kv=context_kv)

        model.velocity = velocity
        try:
            yield
        finally:
            model.__dict__.pop("velocity", None)
            graphs = state.get("graphs")
            stats["cudaGraphs"] = len(graphs.entries) if graphs is not None else 0


@contextmanager
def applied(runtime: Any, request: Any, candidates: frozenset[str], *, cache: Any, base_key: tuple[Any, ...],
            stats: dict[str, Any], graph_work_limit: int | None = None) -> Iterator[None]:
    """Install the enabled candidates for one synthesize call; every original is restored on exit.

    V1 swaps an engine module global (`model.get_timestep_embedding`) for the whole process,
    outside upstream's `_infer_lock`.  This is safe only because the worker and the validator
    synthesize from one thread; a concurrent caller would run its "eager" call through the
    patched (arithmetically identical) embedding.
    """
    import torch

    model = runtime.model
    with ExitStack() as stack:
        if "V2" in candidates and not continuation(request):
            stack.enter_context(shared_conditions(torch, model, cache, base_key, stats))
        if "V3" in candidates:
            stack.enter_context(patched_attention(torch, model))
        if "V1" in candidates:
            stack.enter_context(_graph_velocity(torch, model, stats, work_limit=graph_work_limit,
                                                num_candidates=int(getattr(request, "num_candidates", 1) or 1)))
        yield


def continuation(request: Any) -> bool:
    """Continuation requests condition on other text, so their encodings are never shared."""
    return bool(getattr(request, "original_text", None) or getattr(request, "continuation_wav", None)
                or getattr(request, "continuation_latent", None))
