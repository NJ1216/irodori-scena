"""Validation and application of a user's edit to one LLM model card (display name and model settings)."""
from __future__ import annotations

from typing import Any

from server.app_deps import HTTPException
from server.modules.llm_card_defaults import _unknown_structured_output
from server.registry import deps

MEMORY_GUARDS = {"safe", "balanced", "aggressive"}
COMPATIBILITY_SETTINGS = {"contextLimit", "thinking", "trustRemoteCode", "memoryGuard", "mtp"}
SAMPLING_SETTINGS = {"temperature", "topP", "topK", "minP", "repetitionPenalty"}


def apply_card_update(card: dict[str, Any], options: dict[str, Any]) -> None:
    """Apply a user edit to `card` in place; a bad field raises 422 and nothing is saved by the caller."""
    if "displayName" in options:
        display_name = options["displayName"]
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name.strip()) > 160:
            raise HTTPException(status_code=422, detail="表示名を1〜160文字で指定してください。")
        card["displayName"] = display_name.strip()
    settings = dict(card.get("settings") or {})
    updates = options.get("settings")
    if not isinstance(updates, dict):
        raise HTTPException(status_code=422, detail="モデル設定を指定してください。")
    allowed = COMPATIBILITY_SETTINGS | SAMPLING_SETTINGS | {"ttlSeconds"}
    if unknown := set(updates) - allowed:
        raise HTTPException(status_code=422, detail=f"未対応のモデル設定です: {', '.join(sorted(unknown))}")
    context_limit = updates.get("contextLimit", settings.get("contextLimit"))
    if context_limit is not None and (
        isinstance(context_limit, bool)
        or not isinstance(context_limit, int)
        or context_limit < 256
        or context_limit > 1_048_576
    ):
        raise HTTPException(status_code=422, detail="context上限は256〜1048576の整数で指定してください。")
    ttl = updates.get("ttlSeconds", settings.get("ttlSeconds", 300))
    if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl < 0 or ttl > 86400:
        raise HTTPException(status_code=422, detail="TTLは0〜86400秒の整数で指定してください。")
    guard = updates.get("memoryGuard", settings.get("memoryGuard", "safe"))
    if guard not in MEMORY_GUARDS:
        raise HTTPException(status_code=422, detail="メモリガードはSafe、Balanced、Aggressiveから選択してください。")
    for name in ("thinking", "trustRemoteCode", "mtp"):
        if name in updates and not isinstance(updates[name], bool):
            raise HTTPException(status_code=422, detail=f"{name}は真偽値で指定してください。")
    sampling_ranges = {
        "temperature": (0, 2),
        "topP": (0, 1),
        "topK": (0, 1000),
        "minP": (0, 1),
        "repetitionPenalty": (0, 2),
    }
    for name, (minimum, maximum) in sampling_ranges.items():
        value = updates.get(name, settings.get(name))
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float)) or value < minimum or value > maximum
        ):
            raise HTTPException(status_code=422, detail=f"{name}は{minimum}〜{maximum}の数値で指定してください。")
    if updates.get("mtp"):
        deps.resolve_mtp_draft(card.get("localMetadata"))
    changed_compatibility = any(
        name in updates and updates[name] != settings.get(name) for name in COMPATIBILITY_SETTINGS
    )
    card["settings"] = {**settings, **updates, "contextLimit": context_limit, "ttlSeconds": ttl, "memoryGuard": guard}
    if changed_compatibility:
        card["testStatus"] = {"state": "untested", "checkedAt": None, "errorCategory": None}
        capabilities = dict(card.get("capabilities") or {})
        capabilities["structuredOutput"] = _unknown_structured_output()
        card["capabilities"] = capabilities
