from __future__ import annotations

from server.app_deps import math
from server.registry import deps


def minimum_acceptable_characters(target: int) -> int:
    return max(math.ceil(target * 0.95), target - 500)


def draft_generation_target(target: int) -> int:
    """Return the dialogue goal while keeping the author's duration target intact."""
    return (max(0, target) * 110 + 99) // 100


def required_draft_developments(target: int, max_block: int, chapter_count: int) -> int:
    """Size technical generation work without exposing it as story chapters."""
    capacity_slots = math.ceil(target / max(1, max_block * 0.25))
    return max(1, chapter_count, capacity_slots)


deps.register(__name__, [
    "draft_generation_target", "required_draft_developments", "minimum_acceptable_characters",
])
