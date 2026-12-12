"""Size a local LLM context from the machine's memory and the model's KV layout, and a job's need before it starts.

See decisions/Local LLM context sizing per job and machine.md and docs/notes/inference-findings.md
(Local LLM context sizing, 2026-12-11 JST) for the recorded numbers behind the constants.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from server.registry import deps

GIB = 1024 ** 3
STANDARD_CONTEXTS = (4096, 8192, 16384, 32768, 65536)
MIN_CONTEXT = STANDARD_CONTEXTS[0]
MAX_CONTEXT = STANDARD_CONTEXTS[-1]
KV_ELEMENT_BYTES = 2  # f16/bf16 KV, whatever the weight quantization
LLAMA_SWA_BATCH_TOKENS = 512  # llama.cpp keeps the window plus one batch for a sliding layer
DIRECTION_JOB_CONTEXT = 32768  # a 30-line AI-direction chunk (direction_chunk_size_for_context)

# Draft projection (recorded: planning prompts <= 6,308 characters; dialogue system <= 7,586 plus a first user
# message of 1,484-3,348; the history grew 0.6-1.63 characters per target character; late calls reserved
# 552-2,524 output tokens).
DRAFT_PLAN_CHARACTERS = 6500
DRAFT_DIALOGUE_CHARACTERS = 9000
DRAFT_HISTORY_PER_TARGET_CHARACTER = 1.6
DRAFT_LATE_OUTPUT_TOKENS = 2048
DRAFT_FIRST_OUTPUT_TOKENS = 4096
DRAFT_PLAN_OUTPUT_RANGE = (2048, 5120)
DRAFT_PLAN_OUTPUT_PER_TARGET_CHARACTER = 0.56


@dataclass(frozen=True)
class KvLayout:
    """KV bytes that grow with every token (full-attention layers) and bytes fixed per sequence (windows, states)."""

    bytes_per_token: int
    fixed_bytes: int


def safety_bytes(total: int) -> int:
    return max(2 * GIB, int(total * 0.10))


def tokens_within(headroom: int, layout: KvLayout) -> int:
    room = headroom - layout.fixed_bytes
    if room <= 0:
        return 0
    return MAX_CONTEXT if layout.bytes_per_token <= 0 else room // layout.bytes_per_token


def largest_context_within(tokens: int, maximum: int = MAX_CONTEXT) -> int:
    """The largest standard size within the tokens; never below the minimum standard size."""
    return max((size for size in STANDARD_CONTEXTS if size <= min(tokens, maximum)), default=MIN_CONTEXT)


def smallest_context_for(need: int, maximum: int = MAX_CONTEXT) -> int:
    """The smallest standard size that holds the need; the maximum when none does."""
    return next((size for size in STANDARD_CONTEXTS if need <= size <= maximum), maximum)


def memory_context_ceiling(layout: KvLayout | None, *, total: int | None, available: int | None, model_bytes: int,
                           reserve_bytes: int = 0, maximum: int = MAX_CONTEXT) -> int | None:
    """Largest standard context whose KV fits the free memory left after the weights, reserves and safety."""
    if layout is None or total is None or available is None:
        return None
    headroom = available - model_bytes - reserve_bytes - safety_bytes(total)
    return largest_context_within(tokens_within(headroom, layout), maximum)


def _positive(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _per_layer(value: Any, layers: int) -> list[int] | None:
    if isinstance(value, list) and len(value) == layers and all(isinstance(item, int) for item in value):
        return [int(item) for item in value]
    single = _positive(value)
    return [single] * layers if single else None


def _sliding_layers(values: dict[str, Any], prefix: str, layers: int) -> list[bool]:
    """Per-layer sliding flags; unknown patterns count every layer as full attention (conservative)."""
    window = _positive(values.get(f"{prefix}attention.sliding_window"))
    pattern = values.get(f"{prefix}attention.sliding_window_pattern")
    if not window:
        return [False] * layers
    if isinstance(pattern, list) and len(pattern) == layers:
        return [bool(item) for item in pattern]
    period = _positive(pattern)
    if period and period > 1:
        return [(index + 1) % period != 0 for index in range(layers)]
    return [False] * layers


def kv_layout_from_gguf(values: dict[str, Any]) -> KvLayout | None:
    """KV layout from GGUF metadata (llama.cpp files, Ollama /api/show model_info); None when keys are missing."""
    architecture = values.get("general.architecture")
    if not isinstance(architecture, str):
        return None
    prefix = f"{architecture}."
    layers = _positive(values.get(f"{prefix}block_count"))
    heads = _per_layer(values.get(f"{prefix}attention.head_count_kv"), layers or 0)
    key = _positive(values.get(f"{prefix}attention.key_length"))
    value = _positive(values.get(f"{prefix}attention.value_length")) or key
    if key is None and _positive(values.get(f"{prefix}embedding_length")) and _positive(values.get(f"{prefix}attention.head_count")):
        key = value = values[f"{prefix}embedding_length"] // values[f"{prefix}attention.head_count"]
    if not layers or not heads or not key or not value:
        return None
    key_swa = _positive(values.get(f"{prefix}attention.key_length_swa")) or key
    value_swa = _positive(values.get(f"{prefix}attention.value_length_swa")) or value
    window = _positive(values.get(f"{prefix}attention.sliding_window")) or 0
    stored = layers - (_positive(values.get(f"{prefix}attention.shared_kv_layers")) or 0)
    sliding = _sliding_layers(values, prefix, layers)
    growing = fixed = 0
    for index in range(max(0, stored)):
        if sliding[index]:
            fixed += heads[index] * (key_swa + value_swa) * KV_ELEMENT_BYTES * (window + LLAMA_SWA_BATCH_TOKENS)
        else:
            growing += heads[index] * (key + value) * KV_ELEMENT_BYTES
    return KvLayout(growing, fixed)


def draft_job_need(tokens_per_character: float, target_characters: int, extra_characters: int = 0) -> int:
    """Context the largest call of a draft job needs: planning, the first dialogue call or the last one."""
    def prompt(characters: float) -> int:
        return math.ceil(characters * tokens_per_character) + 128

    target = max(0, int(target_characters))
    low, high = DRAFT_PLAN_OUTPUT_RANGE
    plan = prompt(DRAFT_PLAN_CHARACTERS + extra_characters) + min(
        high, max(low, math.ceil(target * DRAFT_PLAN_OUTPUT_PER_TARGET_CHARACTER)))
    first = prompt(DRAFT_DIALOGUE_CHARACTERS + extra_characters) + min(
        DRAFT_FIRST_OUTPUT_TOKENS, deps.draft_output_tokens_for_characters(target))
    last = prompt(DRAFT_DIALOGUE_CHARACTERS + extra_characters + target * DRAFT_HISTORY_PER_TARGET_CHARACTER) + (
        DRAFT_LATE_OUTPUT_TOKENS)
    return max(plan, first, last) + deps.DRAFT_CONTEXT_SAFETY_MARGIN


def call_need(input_tokens: int, output_tokens: int) -> int:
    return input_tokens + output_tokens + deps.DRAFT_CONTEXT_SAFETY_MARGIN
