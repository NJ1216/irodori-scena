"""Which API requests the undo history tracks and which slice of the project each scope covers."""
from __future__ import annotations

from typing import Any


def _scope_for(path: str, method: str) -> str | None:
    if method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return None
    if path.endswith("/overlap-mix") or path.endswith("/cue-mix"):
        # These endpoints only populate disposable derived-audio caches.
        return None
    if path.startswith("/api/pronunciation-dictionary"):
        return "pronunciation"
    if path.startswith("/api/characters") or path == "/api/project/apply-global-cast-updates":
        # Candidate preview/cleanup is deliberately temporary UI state.
        return None if "/candidates" in path else "characters"
    if (
        path == "/api/project"
        or path in {"/api/project/metadata", "/api/project/settings"}
        or path.startswith("/api/scenes/")
        or path.startswith("/api/lines/")
        or path == "/api/project/switch-characters"
    ):
        return "script"
    if path in {"/api/project/clear-takes", "/api/project/import-script", "/api/lines/cleanup-takes"}:
        return "script"
    return None


def _mutates_media(path: str, method: str) -> bool:
    return (
        any(
            fragment in path
            for fragment in ("/generate", "/regenerate", "/takes/", "/cue-mix", "/overlap-mix", "/clear-takes", "/cleanup-takes")
        )
        or path == "/api/lines/batch-delete"
        or (method == "DELETE" and path.startswith("/api/scenes/"))
    )


def _project_part(value: dict[str, Any], scope: str) -> Any:
    if scope == "characters":
        return value.get("characters")
    if scope == "pronunciation":
        return value.get("pronunciationDictionary")
    return {key: item for key, item in value.items() if key not in {"revision", "characters"}}
