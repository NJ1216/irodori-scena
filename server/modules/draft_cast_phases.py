from __future__ import annotations

from typing import Any

from server.registry import deps
from server.modules.llm_prompt_profile import canonical_prompt_json

SHARED_JOB_HEADER = (
    "以下はこの台本生成ジョブの全呼び出しで共通の資料である。"
    "participating_castsは参加キャスト、theme_or_situationは作者が指定したテーマ・状況を示す。\n"
)


def draft_dialogue_cast_context(cast_context: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove plan-only introduction seeds before dialogue writing."""
    return [
        {
            key: value
            for key, value in cast.items()
            if key not in {"reader_facing_introduction_seed", "reader_facing_role_seed"}
        }
        for cast in cast_context
    ]


def draft_performance_cast_context(cast_context: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only identity, delivery constraints, and relationships for acting."""
    result: list[dict[str, Any]] = []
    for cast in cast_context:
        if "summary" in cast:
            delivery: Any = {
                "exact_profile": cast.get("exact_profile", {}), "summary": cast.get("summary", ""),
            }
        else:
            labels = ("一人称:", "二人称:", "通常の呼び方:", "基本の敬称:",
                      "通常の呼び方の補足:", "性格:", "話し方:")
            delivery = "\n".join(line for line in str(cast.get("profile", "")).splitlines()
                                  if line.startswith(labels)) or "（追加の話し方設定なし）"
        item = {
            "cast": cast.get("cast", ""),
            "name": cast.get("name", ""),
            "delivery_constraints": delivery,
            "relations": cast.get("relations", []),
        }
        preferences = cast.get("preferences", {})
        if isinstance(preferences, dict):
            expression = {key: preferences[key] for key in ("emoji", "tags") if preferences.get(key)}
            if expression:
                item["preferences"] = expression
        result.append(item)
    return result


def uses_shared_job_block(request: Any) -> bool:
    """v5 (tags) jobs open every draft call with the shared block; v4.1 prompts stay pinned byte-identical."""
    return getattr(request, "expression_control", "emoji") == "tags"


def draft_shared_job_block(request: Any, cast_context: list[dict[str, Any]]) -> str:
    """The job-constant opening of the planning, single-stage and dialogue system prompts, byte-identical in each so
    a local KV cache reuses it from one call to the next. The casts take the dialogue form (no introduction seeds)."""
    shared = {"participating_casts": draft_dialogue_cast_context(cast_context), "theme_or_situation": request.theme}
    return SHARED_JOB_HEADER + canonical_prompt_json(shared) + "\n\n"


_PLANNING_SEEDS = ("reader_facing_introduction_seed", "reader_facing_role_seed")


def draft_introduction_seeds(cast_context: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The planning-only seeds (introduction and role) the shared block leaves out, sent in the planning user message
    so planning still receives every cast field it received before the block moved to the system prompt."""
    seeds = []
    for cast in cast_context:
        values = {key: str(cast[key]) for key in _PLANNING_SEEDS if key in cast}
        if values:
            seeds.append({"cast": str(cast.get("cast", "")), **values})
    return seeds


deps.register(__name__, [
    "draft_dialogue_cast_context", "draft_introduction_seeds", "draft_performance_cast_context",
    "draft_shared_job_block", "uses_shared_job_block",
])
