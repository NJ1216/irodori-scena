"""Size the built-in oMLX hot cache from the model's KV layout and the machine's memory.

The hot cache is oMLX's RAM-only prefix cache (SCENA runs it with
`OMLX_HOT_CACHE_ONLY=1`, so nothing spills to the SSD). oMLX stores only full
blocks, evicts the least recently stored block first (a prompt's own prefix),
and drops evicted blocks. A cap smaller than one job prompt therefore gives no
reuse at all, while a cap larger than needed only holds RAM. The block rules
below mirror the bundled oMLX scheduler (`_align_block_size_with_rotating_window`,
`_enlarge_block_size_for_arrays_cache`, boundary snapshots per block); check
them again when oMLX is updated. See docs/notes/inference-findings.md.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from server.modules.local_context_capacity import KvLayout

MIB = 1024 ** 2
GIB = 1024 ** 3
DEFAULT_BLOCK_TOKENS = 256
ROTATING_BLOCK_MIN, ROTATING_BLOCK_MAX = 512, 1024
ARRAYS_CACHE_BLOCK_TOKENS = 2048
JOB_PROMPT_TOKENS = 8192  # longest prompt one SCENA job is expected to send
SMALL_CACHE_BYTES = 512 * MIB
BLOCK_MARGIN = 1.05  # bytes per block are an estimate; a short estimate would evict the prefix
GUARD_SHARE = {"safe": 0.06, "balanced": 0.12, "aggressive": 0.20}


@dataclass(frozen=True)
class KvBlockProfile:
    block_tokens: int
    bytes_per_block: int
    full_layers: int
    sliding_layers: int
    recurrent_layers: int


@dataclass(frozen=True)
class MemoryInputs:
    total: int | None
    available: int | None
    model_bytes: int
    tts_reserve: int


@dataclass(frozen=True)
class HotCacheDecision:
    bytes: int
    reason: str
    blocks: int = 0
    block_tokens: int = 0
    bytes_per_block: int = 0

    def cli_value(self) -> str:
        return str(self.bytes)


def _text_config(config: dict[str, Any]) -> dict[str, Any]:
    text = config.get("text_config")
    return text if isinstance(text, dict) else config


def _positive(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _layer_types(text: dict[str, Any], layers: int) -> list[str]:
    declared = text.get("layer_types")
    if isinstance(declared, list) and len(declared) == layers:
        return [str(item) for item in declared]
    pattern = _positive(text.get("sliding_window_pattern"))
    if pattern and _positive(text.get("sliding_window")):
        return ["full_attention" if index % pattern == pattern - 1 else "sliding_attention" for index in range(layers)]
    interval = _positive(text.get("full_attention_interval"))
    if interval and text.get("linear_num_value_heads"):
        return ["full_attention" if (index + 1) % interval == 0 else "linear_attention" for index in range(layers)]
    if text.get("use_sliding_window") and _positive(text.get("sliding_window")):
        return ["sliding_attention"] * layers
    return ["full_attention"] * layers


def _block_tokens(window: int | None, recurrent: bool) -> int:
    if window:
        if window >= ROTATING_BLOCK_MIN:
            return window
        multiple = math.ceil(ROTATING_BLOCK_MIN / window) * window
        return multiple if multiple <= ROTATING_BLOCK_MAX else max(window, ROTATING_BLOCK_MAX // window * window)
    return ARRAYS_CACHE_BLOCK_TOKENS if recurrent else DEFAULT_BLOCK_TOKENS


def _dtype_bytes(text: dict[str, Any], config: dict[str, Any]) -> int:
    dtype = str(text.get("dtype") or text.get("torch_dtype") or config.get("torch_dtype") or "bfloat16")
    return 4 if "32" in dtype else 2  # quantized weights do not shrink the KV cache


def _recurrent_state_bytes(text: dict[str, Any], dt: int) -> int:
    """Gated DeltaNet state snapshot per block: recurrent state in fp32 plus the conv tail."""
    v_heads = _positive(text.get("linear_num_value_heads")) or 0
    k_heads = _positive(text.get("linear_num_key_heads")) or v_heads
    k_dim = _positive(text.get("linear_key_head_dim")) or 0
    v_dim = _positive(text.get("linear_value_head_dim")) or 0
    kernel = _positive(text.get("linear_conv_kernel_dim")) or 4
    recurrent = v_heads * k_dim * v_dim * 4
    conv = (kernel - 1) * (2 * k_heads * k_dim + v_heads * v_dim) * dt
    return recurrent + conv


@dataclass(frozen=True)
class _KvShape:
    text: dict[str, Any]
    stored: list[str]
    heads: int
    head_dim: int
    full_heads: int
    full_dim: int
    window: int | None
    dt: int


def _kv_shape(config: dict[str, Any]) -> _KvShape | None:
    text = _text_config(config)
    layers = _positive(text.get("num_hidden_layers"))
    heads = _positive(text.get("num_key_value_heads")) or _positive(text.get("num_attention_heads"))
    head_dim = _positive(text.get("head_dim"))
    if head_dim is None and heads and _positive(text.get("hidden_size")) and _positive(text.get("num_attention_heads")):
        head_dim = text["hidden_size"] // text["num_attention_heads"]
    if not layers or not heads or not head_dim:
        return None
    types = _layer_types(text, layers)
    stored = types[: layers - (_positive(text.get("num_kv_shared_layers")) or 0)]  # shared layers store nothing
    window = _positive(text.get("sliding_window")) if "sliding_attention" in stored else None
    return _KvShape(text, stored, heads, head_dim, _positive(text.get("num_global_key_value_heads")) or heads,
                    _positive(text.get("global_head_dim")) or head_dim, window, _dtype_bytes(text, config))


def kv_token_layout(config: dict[str, Any]) -> KvLayout | None:
    """KV bytes per context token (full-attention layers) and per sequence (sliding windows, recurrent states)."""
    shape = _kv_shape(config)
    if shape is None:
        return None
    growing = fixed = 0
    for kind in shape.stored:
        if kind == "sliding_attention":
            fixed += 2 * shape.heads * shape.head_dim * (shape.window or 0) * shape.dt
        elif kind == "linear_attention":
            fixed += _recurrent_state_bytes(shape.text, shape.dt)
        else:
            growing += 2 * shape.full_heads * shape.full_dim * shape.dt  # K and V even when attention_k_eq_v
    return KvLayout(growing, fixed)


def kv_block_profile(config: dict[str, Any]) -> KvBlockProfile | None:
    """Return oMLX's block size and stored bytes per block, or None for an unknown layout."""
    shape = _kv_shape(config)
    if shape is None:
        return None
    text, stored, heads, head_dim, window, dt = shape.text, shape.stored, shape.heads, shape.head_dim, shape.window, shape.dt
    recurrent = "linear_attention" in stored
    block = _block_tokens(window, recurrent)
    full_heads, full_dim = shape.full_heads, shape.full_dim
    total = 0
    for kind in stored:
        if kind == "sliding_attention":
            total += 2 * heads * head_dim * (window or block) * dt  # whole-window snapshot per block
        elif kind == "linear_attention":
            total += _recurrent_state_bytes(text, dt)
        else:
            total += 2 * full_heads * full_dim * block * dt  # K and V even when attention_k_eq_v (conservative)
    return KvBlockProfile(block, total, stored.count("full_attention"), stored.count("sliding_attention"), stored.count("linear_attention"))


def _guard_cap(total: int, guard: str) -> int:
    return int(total * GUARD_SHARE.get(guard, GUARD_SHARE["safe"]))


def _headroom(memory: MemoryInputs) -> int:
    assert memory.total is not None and memory.available is not None
    safety = max(2 * GIB, int(memory.total * 0.10))
    return memory.available - memory.model_bytes - memory.tts_reserve - safety


def _decision(bytes_: int, reason: str, profile: KvBlockProfile | None, blocks: int = 0) -> HotCacheDecision:
    if profile is None:
        return HotCacheDecision(bytes_, reason)
    return HotCacheDecision(bytes_, reason, blocks, profile.block_tokens, profile.bytes_per_block)


def size_hot_cache(profile: KvBlockProfile | None, memory: MemoryInputs, guard: str,
                   job_tokens: int = JOB_PROMPT_TOKENS) -> HotCacheDecision:
    """Pick the hot cache cap: the whole expected request when it fits, else a small cache or none.

    There is no in-between size: oMLX evicts the oldest stored block first, which is the shared
    prefix of the prompt being stored, so a cache that holds only part of the expected request
    keeps no reusable prefix for it and would only hold RAM. `job_tokens` is the expected request:
    8,192 tokens or the card's context limit, whichever is smaller. Sizing per job from the planned
    prompt is not implemented (the cap is fixed at runtime start, before any job is known).
    """
    if memory.total is None or memory.available is None:
        return _decision(SMALL_CACHE_BYTES, "memory unknown: small cache", profile)
    budget = max(0, min(_guard_cap(memory.total, guard), _headroom(memory)))
    if profile is None:
        small = min(SMALL_CACHE_BYTES, budget)
        return _decision(small, "unknown KV layout: small cache" if small else "unknown KV layout, no headroom: off", None)
    block_bytes = math.ceil(profile.bytes_per_block * BLOCK_MARGIN)
    need_blocks = math.ceil(max(job_tokens, profile.block_tokens) / profile.block_tokens)
    fits = budget // block_bytes
    if fits >= need_blocks:
        return _decision(need_blocks * block_bytes, f"holds a {need_blocks * profile.block_tokens}-token job prompt", profile, need_blocks)
    request = need_blocks * profile.block_tokens
    small_blocks = min(SMALL_CACHE_BYTES, budget) // block_bytes
    if small_blocks >= 2:
        return _decision(small_blocks * block_bytes, f"{request}-token request does not fit: small cache for short prompts",
                         profile, small_blocks)
    return _decision(0, f"{request}-token request does not fit and a small cache holds under two blocks: off", profile)


def describe(decision: HotCacheDecision, guard: str, memory: MemoryInputs) -> str:
    def gib(value: int | None) -> str:
        return "unknown" if value is None else f"{value / GIB:.2f} GiB"
    return (f"SCENA hot cache: {gib(decision.bytes)} ({decision.reason}); guard={guard}, "
            f"block={decision.block_tokens} tokens x {gib(decision.bytes_per_block)}, blocks={decision.blocks}, "
            f"total={gib(memory.total)}, available={gib(memory.available)}, model={gib(memory.model_bytes)}, "
            f"tts_reserve={gib(memory.tts_reserve)}")
