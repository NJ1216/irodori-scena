"""Which expression generation an AI job uses, decided once by the server at job start."""

from __future__ import annotations

from typing import Any, Literal, TypeVar

from server.modules.speech_rate_range import engine_speech_rate_fields
from server.modules.tag_kinds import ALL_TAG_GROUPS, TAG_GROUPS, group_labels
from server.registry import deps

ExpressionControl = Literal["emoji", "tags"]
M = TypeVar("M")


def current_expression_control() -> ExpressionControl:
    """Read the selected TTS model's generation; no selection means the v4.1 (emoji) behaviour."""
    capabilities = deps.selected_model_capabilities() or {}
    return "tags" if capabilities.get("expressionControl") == "tags" else "emoji"


def with_expression_control(request: M) -> M:
    """Copy the request with the generation read now; the job never reads it again. Its AI 話速 ranges are
    fitted into that generation's range, so the prompt and acceptance use one range (the project 話速 is kept)."""
    control = current_expression_control()
    update = {"expression_control": control, **engine_speech_rate_fields(request, v5=control == "tags")}
    return request.model_copy(update=update)  # type: ignore[attr-defined]


def splits_tag_kinds(request: Any) -> bool:
    """Requests that carry the three kind switches; the script assistant has one switch for every kind."""
    return getattr(request, "sound_tags", None) is not None


def enabled_tag_kinds(request: Any, character_id: str) -> frozenset[str]:
    """Which tag kinds (expression, sound, scope) one cast may use; always none on an emoji job.

    Drafts: the cast's own three switches, falling back to the request-level ones. AI direction: the job-level
    kinds, gated by the cast's single tag switch (`tag_expressions`).
    """
    if getattr(request, "expression_control", "emoji") != "tags":
        return frozenset()
    settings = getattr(request, "cast_settings", {})
    cast_setting = settings.get(character_id) if isinstance(settings, dict) else None
    if not splits_tag_kinds(request):
        on = cast_setting.tag_expressions if cast_setting is not None else getattr(request, "tag_expressions", False)
        return ALL_TAG_GROUPS if on else frozenset()
    if getattr(request, "requires_job_tag_item", False):
        if cast_setting is not None and not cast_setting.tag_expressions:
            return frozenset()
        source = request
    else:
        source = cast_setting if cast_setting is not None else request
    flags = (source.tag_expressions, source.sound_tags, source.scope_tags)
    return frozenset(group for group, on in zip(TAG_GROUPS, flags) if on)


def tag_enabled_for_cast(request: Any, character_id: str) -> bool:
    """Whether the cast may use any tag kind."""
    return bool(enabled_tag_kinds(request, character_id))


def tag_kinds_in_play(request: Any) -> frozenset[str]:
    """The union of every cast's kinds."""
    return frozenset().union(*(enabled_tag_kinds(request, cast_id) for cast_id in _cast_ids(request)))


def tag_preference(request: Any, character_id: str) -> dict[str, str]:
    """The cast-context tag preference: 許可 or 禁止, plus the allowed kinds when the request splits them."""
    kinds = enabled_tag_kinds(request, character_id)
    preference = {"tags": "許可" if kinds else "禁止"}
    if kinds and splits_tag_kinds(request):
        preference["tag_kinds"] = group_labels(kinds)
    return preference


def cast_expression_preference(request: Any, character_id: str, settings: Any) -> dict[str, str]:
    """The cast-context preference for the job's generation: `emoji` on v4.1, `tags` on a tags job."""
    if getattr(request, "expression_control", "emoji") == "tags":
        return tag_preference(request, character_id)
    return {"emoji": "許可" if settings and settings.emoji_expressions else "禁止"}


def _cast_ids(request: Any) -> list[str]:
    if hasattr(request, "character_ids"):
        return list(request.character_ids)
    if hasattr(request, "character_id"):
        return [str(request.character_id)]
    return list(getattr(request, "cast_settings", {}))
