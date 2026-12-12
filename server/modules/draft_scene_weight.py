"""Scene weights chosen by the plan model, as planned character shares (docs/notes/ai-draft-pipeline.md)."""
from __future__ import annotations

import re
from typing import Any

WEIGHT_VALUES = ("light", "normal", "climax")
# A light scene keeps two exchanges or more (~5 lines of 45 characters); a climax still fits one dialogue call.
WEIGHT_RATIOS = {"light": 0.6, "normal": 1.0, "climax": 1.5}
_SPELLINGS = {
    "light": ("light", "lite", "small", "short", "minor", "軽い", "軽め", "軽", "小", "短い", "短め", "つなぎ"),
    "normal": ("normal", "medium", "standard", "regular", "普通", "標準", "通常", "中"),
    "climax": ("climax", "peak", "heavy", "major", "highlight", "山場", "やまば", "クライマックス", "見せ場",
               "重い", "重め", "盛り上がり", "大"),
}
_LOOKUP = {spelling.casefold(): value for value, spellings in _SPELLINGS.items() for spelling in spellings}
_DECORATION = re.compile(r"[\s「」『』\"'()（）\[\]【】:：=＝・.。、,]+")

PLAN_WEIGHT_INSTRUCTION = (
    "\n各場面には weight を一つ選んでください。軽い場面（つなぎ・短いやり取り）は light、普通の場面は normal、"
    "山場（物語の転換・決着など最も大事な場面）は climax と書きます。この三つ以外の値や数値は書かないでください。"
    "山場は全体の要所に絞り、結末の場面も内容に応じて選びます。"
)


def scene_weight(value: Any) -> str:
    """The weight a scene was given; a missing or unreadable value is `normal` (never a reason to drop the scene)."""
    if not isinstance(value, str):
        return "normal"
    key = _DECORATION.sub("", value).casefold()
    return _LOOKUP.get(key, "normal")


def weighted_allocation(total: int, weights: list[str], capacity: int) -> list[int]:
    """`total` characters in proportion to the weights, each at most `capacity` while the rest can still take the
    excess; the parts always sum to `total`."""
    count = len(weights)
    if count <= 0:
        return []
    ratios = [WEIGHT_RATIOS.get(weight, 1.0) for weight in weights]
    capped: dict[int, int] = {}
    while True:
        free = [index for index in range(count) if index not in capped]
        left = total - sum(capped.values())
        scale = sum(ratios[index] for index in free)
        over = [index for index in free if left * ratios[index] / scale > capacity] if free and scale else []
        if not over or len(over) == len(free):
            break
        capped.update({index: capacity for index in over})
    raw = {index: left * ratios[index] / scale for index in free} if free and scale else {}
    result = [capped.get(index, int(raw.get(index, 0))) for index in range(count)]
    remainder = total - sum(result)
    order = sorted(free, key=lambda index: (raw[index] - int(raw[index]), -index), reverse=True)
    for index in order[:max(0, remainder)]:
        result[index] += 1
    return result
