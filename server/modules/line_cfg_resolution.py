"""Pure CFG-scale resolution for one line render (kept out of script_routes)."""

from __future__ import annotations

from typing import Any

BASE_CFG_DEFAULTS = (("textCfg", 3.0), ("voiceCfg", 5.0), ("captionCfg", 3.0))
TAG_CFG_KEYS = ("styleCfg", "tagCfg")
_TAG_FALLBACK = 5.0
_RUNTIME_CFG_KEYS = frozenset({"textCfg", "voiceCfg", "captionCfg", "quality"})


def resolve_effective_cfg(
    capabilities: dict[str, Any],
    saved_settings: dict[str, Any],
    line: dict[str, Any],
    project_settings: dict[str, Any],
) -> dict[str, Any]:
    """Resolve the scales used for a render: take, then line, then project, then capability default.

    A model without runtime CFG gets none. styleCfg and tagCfg exist only for a
    tags model, so a v4.x take never records them.
    """
    if not capabilities.get("supportsRuntimeCfg", True):
        return {}
    cfg = {key: saved_settings.get(key, line.get(key, project_settings.get(key, default))) for key, default in BASE_CFG_DEFAULTS}
    if capabilities.get("expressionControl") == "tags":
        defaults = {item.get("key"): item.get("default") for item in capabilities.get("cfgScales") or []}
        for key in TAG_CFG_KEYS:
            for source in (saved_settings, line, project_settings):
                if source.get(key) is not None:
                    cfg[key] = source[key]
                    break
            else:
                cfg[key] = defaults.get(key, _TAG_FALLBACK)
    return cfg


def sampling_project_settings(capabilities: dict[str, Any], project_settings: dict[str, Any]) -> dict[str, Any]:
    """Project settings forwarded to inference; fixed-CFG models drop the runtime scales."""
    if capabilities.get("supportsRuntimeCfg", True):
        return project_settings
    return {key: value for key, value in project_settings.items() if key not in _RUNTIME_CFG_KEYS}
