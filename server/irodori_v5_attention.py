"""SCENA replacement of the v5 JointAttention forward for candidate V3.

V3 computes the rotary positions, cos/sin and the key mask once per packed batch
instead of in every layer and step.  Every arithmetic operation is upstream's
(`irodori_tts.model.JointAttention.forward`, `layers.rotary`) on identical
inputs, so the output is the same tensor values.  The caches live for one
generation and hold references to their keys so object ids cannot be reused.
"""

from __future__ import annotations

import types
from contextlib import contextmanager
from typing import Any, Iterator


class AttentionCache:
    """Per-generation values shared by every layer and step."""

    def __init__(self, torch: Any) -> None:
        self.torch = torch
        self.rotary: dict[tuple[Any, ...], tuple[Any, Any, Any]] = {}
        self.masks: dict[tuple[Any, ...], tuple[Any, Any, Any]] = {}

    def cos_sin(self, target_start: Any, n: int, dim: int, device: Any) -> tuple[Any, Any]:
        key = (id(target_start), n, dim, str(device))
        entry = self.rotary.get(key)
        if entry is None:
            torch = self.torch
            positions = target_start[:, None] + torch.arange(n, device=device)[None]
            inv = 10000.0 ** (-torch.arange(0, dim, 2, device=device).float() / dim)
            angle = positions.float()[:, :, None] * inv
            entry = self.rotary[key] = (target_start, angle.cos()[:, :, None], angle.sin()[:, :, None])
        return entry[1], entry[2]

    def allowed(self, mask: Any, conditions: Any) -> Any:
        key = (id(mask), id(conditions))
        entry = self.masks.get(key)
        if entry is None:
            entry = self.masks[key] = (mask, conditions, _allowed(self.torch, mask, conditions))
        return entry[2]

    def clear(self) -> None:
        self.rotary.clear()
        self.masks.clear()


def _allowed(torch: Any, mask: Any, conditions: Any) -> Any:
    return torch.cat(
        (mask, conditions.text_mask, conditions.speaker_mask, conditions.voice_mask,
         conditions.style_mask, conditions.prefix_mask),
        1,
    )[:, None, None, :]


def _half_rotary_cached(torch: Any, x: Any, cos: Any, sin: Any) -> Any:
    """`layers.half_rotary` with precomputed cos/sin; one float view of the rotated half."""
    first, rest = x.chunk(2, dim=-2)
    as_float = first.float()
    a, b = as_float[..., 0::2], as_float[..., 1::2]
    rotated = torch.stack((a * cos - b * sin, a * sin + b * cos), -1).flatten(-2).to(first.dtype)
    return torch.cat((rotated, rest), dim=-2)


def _forward(self: Any, cache: AttentionCache, upstream: Any, functional: Any,
             x: Any, conditions: Any, mask: Any, context_kv: Any = None) -> Any:
    if context_kv is None:
        return upstream(x, conditions, mask, context_kv)
    torch = cache.torch
    b, n, d = x.shape
    q = self.q_norm(self.wq(x).reshape(b, n, self.heads, self.head_dim))
    k = self.k_norm(self.wk(x).reshape(b, n, self.heads, self.head_dim))
    cos, sin = cache.cos_sin(conditions.target_start, n, self.head_dim, x.device)
    q, k = _half_rotary_cached(torch, q, cos, sin), _half_rotary_cached(torch, k, cos, sin)
    allowed = cache.allowed(mask, conditions)
    v = self.wv(x).reshape(b, n, self.heads, self.head_dim)
    keys, values = [k], [v]
    for i in range(0, len(context_kv), 2):
        keys.append(context_kv[i])
        values.append(context_kv[i + 1])
    all_keys, all_values = torch.cat(keys, 1), torch.cat(values, 1)
    y = functional.scaled_dot_product_attention(
        q.transpose(1, 2), all_keys.transpose(1, 2), all_values.transpose(1, 2), attn_mask=allowed,
    )
    y = y.transpose(1, 2).reshape(b, n, d) * torch.sigmoid(self.gate(x))
    return self.wo(y)


@contextmanager
def patched_attention(torch: Any, model: Any) -> Iterator[AttentionCache]:
    """Install the forward on every block's attention for one generation, then restore it."""
    import torch.nn.functional as functional

    cache = AttentionCache(torch)
    attentions = [block.attention for block in model.blocks]
    try:
        for attention in attentions:
            upstream = attention.forward

            def forward(self: Any, *args: Any, _upstream: Any = upstream, **kwargs: Any) -> Any:
                return _forward(self, cache, _upstream, functional, *args, **kwargs)

            attention.forward = types.MethodType(forward, attention)
        yield cache
    finally:
        for attention in attentions:
            attention.__dict__.pop("forward", None)
        cache.clear()
