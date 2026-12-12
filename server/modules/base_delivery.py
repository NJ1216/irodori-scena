"""A line's base delivery: the v5 expression tags prepended to its text when sent to the model.

The stored value is a list of free-form delivery phrases on the line (and on a take that
used it). It is never part of the line text, so exports, subtitles and scripts do not show it.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from server.modules.expression_vocabulary import FREE_TAG_PATTERN


def checked_base_delivery(value: object) -> list[str] | None:
    """The cleaned list, or None when the value is not a valid non-empty base delivery."""
    if not isinstance(value, list) or not value:
        return None
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            return None
        phrase = item.strip()
        if not FREE_TAG_PATTERN.match(phrase) or phrase in cleaned:
            return None
        cleaned.append(phrase)
    return cleaned if FREE_TAG_PATTERN.match(", ".join(cleaned)) else None


def drop_empty_base_delivery(project: dict[str, Any]) -> None:
    """Removes an empty baseDelivery list from the lines of a project about to be saved, so it is never stored empty."""
    for scene in project.get("scenes") or []:
        for line in scene.get("lines") or [] if isinstance(scene, dict) else []:
            if isinstance(line, dict) and line.get("baseDelivery") == []:
                del line["baseDelivery"]


def validated_base_delivery(value: object) -> list[str] | None:
    """Validate a client-supplied base delivery; None or [] means "not specified"."""
    if value is None or value == []:
        return None
    cleaned = checked_base_delivery(value)
    if cleaned is None:
        raise HTTPException(status_code=422, detail="Invalid base delivery.")
    return cleaned


def base_delivery_tag(values: object) -> str | None:
    """The "[a, b]" tag for a valid stored list; None when absent or invalid. Never raises."""
    cleaned = checked_base_delivery(values)
    return f"[{', '.join(cleaned)}]" if cleaned else None


def with_base_delivery(model_text: str, values: object, expression_control: str) -> str:
    tag = base_delivery_tag(values) if expression_control == "tags" else None
    return f"{tag}{model_text}" if tag else model_text


def copied_base_delivery(lines: list[dict[str, Any]], index: int, character_id: str) -> list[str] | None:
    """A copy of the base delivery of the nearest earlier line of this speaker in the scene."""
    for line in reversed(lines[:index]):
        if str(line.get("characterId", "")) == character_id:
            return checked_base_delivery(line.get("baseDelivery"))
    return None
