"""V2: encode the v5 conditions once per call and keep them for retakes of the same line.

Upstream v5 encodes the same conditions twice per call (Duration Predictor and RF
sampling).  This patch returns the first encoding to the second call when every
input tensor the encoder reads is bit-identical, and keeps a byte-bounded,
worker-local LRU of encodings (and the Duration Predictor output for them) for a
retake with a new seed.  A cached entry is used only after the same bitwise input
comparison, so the cache key only narrows the search and never decides equality.
The Duration Predictor is deterministic in eval mode and reads no seed.
"""

from __future__ import annotations

import dataclasses
from contextlib import contextmanager
from typing import Any, Iterator

# What `TextToLatentRFDiT.encode_conditions(batch, include_prefix=False)` reads (engine 2cb61fb).
ENCODER_INPUTS = (
    "text_ids", "text_mask", "voice_ids", "voice_mask", "style_ids", "style_mask",
    "ref_latent", "ref_mask", "speaker_state_override", "speaker_mask_override",
    "prefix_mask", "target_start",
)
_INTEGER_VIEW = {8: "int64", 4: "int32", 2: "int16", 1: "uint8"}


def tensor_bytes(value: Any) -> int:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return sum(tensor_bytes(getattr(value, field.name)) for field in dataclasses.fields(value))
    if isinstance(value, (tuple, list)):
        return sum(tensor_bytes(item) for item in value)
    element_size, elements = getattr(value, "element_size", None), getattr(value, "numel", None)
    if not callable(element_size) or not callable(elements):
        return 0
    return int(element_size() * elements())


def encoder_inputs(batch: Any) -> tuple[tuple[str, Any], ...]:
    return tuple((name, batch.get(name)) for name in ENCODER_INPUTS)


def _bits(torch: Any, tensor: Any) -> Any:
    """Floating tensors compare by bit pattern, so -0.0/0.0 and NaN payloads stay distinct."""
    if tensor.is_floating_point():
        return tensor.contiguous().view(getattr(torch, _INTEGER_VIEW[tensor.element_size()]))
    return tensor


def same_inputs(torch: Any, left: tuple[tuple[str, Any], ...], right: tuple[tuple[str, Any], ...]) -> bool:
    """Bitwise equality of two encoder inputs with one host read."""
    flags = []
    for (left_name, a), (right_name, b) in zip(left, right, strict=True):
        if left_name != right_name or (a is None) != (b is None):
            return False
        if a is None:
            continue
        if tuple(a.shape) != tuple(b.shape) or a.dtype != b.dtype or a.device != b.device:
            return False
        flags.append(torch.equal(_bits(torch, a), _bits(torch, b)) if a.device.type == "cpu"
                     else (_bits(torch, a) == _bits(torch, b)).all())
    device_flags = [flag for flag in flags if not isinstance(flag, bool)]
    if not all(flag for flag in flags if isinstance(flag, bool)):
        return False
    return not device_flags or bool(torch.stack(device_flags).all().item())


class Entry:
    """One encoding with the inputs it was computed from and, once known, its duration."""

    def __init__(self, key: tuple[Any, ...], inputs: tuple[tuple[str, Any], ...], conditions: Any) -> None:
        self.key, self.inputs, self.conditions, self.duration = key, inputs, conditions, None

    def size(self) -> int:
        return tensor_bytes([value for _name, value in self.inputs if value is not None]) \
            + tensor_bytes(self.conditions) + tensor_bytes(self.duration)


class SharedConditions:
    def __init__(self, torch: Any, model: Any, cache: Any, base_key: tuple[Any, ...], stats: dict[str, Any]) -> None:
        self.torch, self.cache, self.base_key, self.stats = torch, cache, base_key, stats
        self.encode_upstream = model.encode_conditions
        self.duration_upstream = model.duration_log_frames
        self.model = model
        self.used: list[Entry] = []
        self.last: tuple[Entry, Any] | None = None

    def encode_conditions(self, batch: Any, *, include_prefix: bool = True) -> Any:
        if include_prefix:
            return self.encode_upstream(batch, include_prefix=include_prefix)
        inputs = encoder_inputs(batch)
        entry = next((item for item in self.used if same_inputs(self.torch, item.inputs, inputs)), None)
        if entry is not None:
            self.stats["conditionShared"] = self.stats.get("conditionShared", 0) + 1
        else:
            key = ("v5-conditions", len(self.used)) + self.base_key
            cached = self.cache.get(key)
            if cached is not None and same_inputs(self.torch, cached.inputs, inputs):
                entry = cached
                self.stats["conditionCacheHits"] = self.stats.get("conditionCacheHits", 0) + 1
            else:
                entry = Entry(key, inputs, self.encode_upstream(batch, include_prefix=False))
                self.cache.put(key, entry, entry.size())
                self.stats["conditionEncodes"] = self.stats.get("conditionEncodes", 0) + 1
            self.used.append(entry)
        self.last = (entry, batch.get("text_ids"))
        return entry.conditions

    def duration_log_frames(self, conditions: Any, text_ids: Any) -> Any:
        last = self.last
        if last is None or conditions is not last[0].conditions or text_ids is not last[1] or self.model.training:
            return self.duration_upstream(conditions, text_ids)
        entry = last[0]
        if entry.duration is not None:
            self.stats["durationCache"] = "hit"
            return entry.duration
        entry.duration = self.duration_upstream(conditions, text_ids)
        self.cache.put(entry.key, entry, entry.size())
        self.stats["durationCache"] = "miss"
        return entry.duration


@contextmanager
def shared_conditions(torch: Any, model: Any, cache: Any, base_key: tuple[Any, ...],
                      stats: dict[str, Any]) -> Iterator[SharedConditions]:
    shared = SharedConditions(torch, model, cache, base_key, stats)
    model.encode_conditions = shared.encode_conditions
    model.duration_log_frames = shared.duration_log_frames
    try:
        yield shared
    finally:
        model.__dict__.pop("encode_conditions", None)
        model.__dict__.pop("duration_log_frames", None)
