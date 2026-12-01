"""Project line and character lookups and their take and voice-candidate media."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from server.registry import deps


def find_character(project: dict[str, Any], character_id: str) -> dict[str, Any]:
    for character in project.get("characters", []):
        if character.get("id") == character_id:
            return character
    raise HTTPException(status_code=404, detail="Character not found.")


def find_line(project: dict[str, Any], line_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    for scene in project.get("scenes", []):
        for line in scene.get("lines", []):
            if line.get("id") == line_id:
                return (scene, line)
    raise HTTPException(status_code=404, detail="Dialogue line not found.")


def remove_line_takes(line_id: str) -> None:
    takes_root = (deps.MEDIA_ROOT / "takes").resolve()
    take_dir = (takes_root / deps.safe_segment(line_id)).resolve()
    try:
        take_dir.relative_to(takes_root)
    except ValueError as error:
        raise HTTPException(status_code=500, detail="Dialogue take directory was invalid.") from error
    if take_dir.exists():
        shutil.rmtree(take_dir)


def archive_line_takes(line: dict[str, Any]) -> None:
    """Keep old WAV references but make them unavailable after a voice change."""
    takes = line.get("takes", [])
    if takes:
        line["archivedTakes"] = line.get("archivedTakes", []) + takes
    line["takes"] = []
    line["selectedTakeId"] = None


def clear_voice_candidates(project: dict[str, Any]) -> None:
    candidates_root = (deps.MEDIA_ROOT / "candidates").resolve()
    for candidate in project.get("candidates", []):
        source = Path(str(candidate.get("file", ""))).resolve()
        try:
            source.relative_to(candidates_root)
        except ValueError:
            continue
        if source.is_file():
            source.unlink()
    project["candidates"] = []


deps.register(__name__, ["archive_line_takes", "clear_voice_candidates", "find_character", "find_line", "remove_line_takes"])
