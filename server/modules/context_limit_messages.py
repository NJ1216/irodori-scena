from __future__ import annotations

CARD_LIMIT_MESSAGE = "LLM要求がモデルカードのContext上限へ収まりません。Context上限を正しい値へ修正してください。"
# Owner-approved wording (2026-12-12 JST) for a ceiling that the free-memory estimate lowered below the model's
# and the card's own limits. Callers pass the cause as data (a bool), never by matching message text.
MEMORY_LIMIT_MESSAGE = "台本生成に必要なメモリが足りません。ほかのアプリやモデルを閉じてから、もう一度お試しください。"


def memory_is_binding(machine_limit: int | None, *other_limits: int | None) -> bool:
    """True when the memory estimate is strictly lower than every other known limit (so memory is the cause)."""
    others = [value for value in other_limits if isinstance(value, int) and not isinstance(value, bool)]
    return isinstance(machine_limit, int) and all(machine_limit < value for value in others)


def context_limit_message(fallback: str, *, memory_limited: bool) -> str:
    return MEMORY_LIMIT_MESSAGE if memory_limited else fallback
