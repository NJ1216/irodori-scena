"""Pure text and number predicates shared by draft dialogue assembly."""
from __future__ import annotations

import math
from typing import Any

from server.registry import deps


def _strict_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def is_inner_monologue_text(value: str) -> bool:
    text = str(value).strip()
    return len(text) >= 2 and text.startswith("（") and text.endswith("）")


deps.register(
    __name__,
    [
        "_strict_float",
        "is_inner_monologue_text",
    ],
)
