"""Per-candidate guidance variation of Voice Design emotion (step-3) requests."""

from __future__ import annotations

import random

_FACTOR_RANGE = (0.8, 1.2)
_MAX_SCALE = 10.0
_V5_TAG_CAP = 6.5  # tag guidance 7 and 9 broke the audio in one test (spec section 17.4)


def varied_keys(is_v5: bool) -> tuple[str, ...]:
    return ("voiceCfg", "styleCfg", "tagCfg") if is_v5 else ("voiceCfg",)


def vary_guidance(values: dict[str, float], index: int, rng: random.Random, is_v5: bool) -> dict[str, float]:
    """Guidance of candidate `index`: the first is exact, later ones scale each step-3 scale by a factor in [0.8, 1.2]."""
    result = dict(values)
    if index == 0:
        return result
    for key in varied_keys(is_v5):
        if key not in values:
            continue
        varied = round(values[key] * rng.uniform(*_FACTOR_RANGE), 1)
        if is_v5 and key == "tagCfg":
            varied = min(varied, max(values[key], _V5_TAG_CAP))
        result[key] = min(max(varied, 0.0), _MAX_SCALE)
    return result


def candidate_guidance(cfg: dict[str, float], count: int, seed: int, is_v5: bool) -> list[dict[str, float]]:
    """Guidance of every candidate of one emotion request, drawn reproducibly from the request seed."""
    rng = random.Random(seed)
    return [vary_guidance(cfg, index, rng, is_v5) for index in range(count)]
