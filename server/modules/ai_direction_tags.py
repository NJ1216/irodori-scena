"""AI-direction helpers for tags models: the per-cast tag kinds and the cast context."""
from __future__ import annotations

import re
from typing import Any

from server.modules.annotation_filter import strip_v5_markup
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


_LEAKED_RECORD = re.compile(r"(?:<[A-Za-z ]+>|\[[A-Za-z ,]+\]|[A-Za-z][A-Za-z ,]*)?@")
_AFTER_RECORD = re.compile(r"(?:</?[A-Za-z ]+>|[\s。、,;；])*")


def without_leaked_tag_records(direction: str, line_text: str) -> str:
    """Remove a `TAG@phrase` record a model wrote into the stage direction; the phrase must open with words of the line.

    An `@` that names nothing in the line stays: what it belongs to is unclear.
    """
    spoken = strip_v5_markup(line_text)
    position = 0
    while leaked := _LEAKED_RECORD.search(direction, position):
        rest = direction[leaked.end():]
        target = next((word for word in ("line_start", "line_end") if rest.startswith(word)), "")
        size = len(target) or next((n for n in range(min(len(rest), len(spoken)), 1, -1) if rest[:n] in spoken), 0)
        if not size:
            position = leaked.end()
            continue
        after = _AFTER_RECORD.match(direction, leaked.end() + size)
        direction, position = direction[:leaked.start()] + direction[after.end():], leaked.start()
    return direction.strip()
