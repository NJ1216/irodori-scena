"""AI-direction helpers for tags models: the per-cast tag kinds and the cast context."""
from __future__ import annotations

from typing import Any

from server.modules.llm_expression_mode import enabled_tag_kinds, tag_preference


NO_TAG_ROW_FLAGS = {"tag_allowed": False, "sound_allowed": False, "scope_allowed": False}


def tag_row_flags(request: Any, character_id: str) -> dict[str, bool]:
    """Which tag kinds the cast of a row may use (the job-level kinds behind the cast's switch, for AI direction)."""
    kinds = enabled_tag_kinds(request, character_id)
    return {"tag_allowed": "expression" in kinds, "sound_allowed": "sound" in kinds, "scope_allowed": "scope" in kinds}


def tag_cast_context(
    request: Any, context: list[dict[str, Any]], cast_alias_by_id: dict[str, str],
) -> list[dict[str, Any]]:
    """Swap the emoji preference of each cast for its tag preference; a tags prompt names no emoji."""
    id_by_alias = {alias: cast_id for cast_id, alias in cast_alias_by_id.items()}
    result = []
    for entry in context:
        preferences = {
            **tag_preference(request, id_by_alias.get(str(entry.get("cast")), "")),
            **{key: value for key, value in dict(entry.get("preferences", {})).items()
               if key not in {"emoji", "tags", "tag_kinds"}},
        }
        result.append({**entry, "preferences": preferences})
    return result
