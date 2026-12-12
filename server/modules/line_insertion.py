"""Atomic project mutations that add a blank line, split a line, or add a cue member."""

from __future__ import annotations

from server.app_deps import Any, HTTPException
from server.modules.base_delivery import copied_base_delivery
from server.registry import deps


def _insert_line_locked(scene_id: str, request: deps.InsertLineRequest) -> dict[str, Any]:
    project = deps.read_project()
    scene = next((item for item in project.get("scenes", []) if item.get("id") == scene_id), None)
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found.")
    if request.split_line_id:
        if request.split_offset is None:
            raise HTTPException(status_code=422, detail="Split position is required.")
        deps.split_dialogue_line(scene, request.split_line_id, request.split_offset, deps.new_id("line"))
        deps.write_project(project)
        return project
    lines = scene.get("lines", [])
    insert_index = len(lines)
    if request.before_line_id:
        insert_index = next((index for index, line in enumerate(lines) if line.get("id") == request.before_line_id), -1)
        if insert_index < 0:
            raise HTTPException(status_code=404, detail="Insertion position was not found.")
        target_cue = deps.cue_for_line(scene, request.before_line_id)
        if target_cue:
            insert_index = lines.index(target_cue[0])
    nearby_line = lines[insert_index] if insert_index < len(lines) else lines[-1] if lines else None
    character_id = str(nearby_line.get("characterId", "")) if nearby_line else str((project.get("characters") or [{}])[0].get("id", ""))
    line = {
        "id": deps.new_id("line"),
        "characterId": character_id,
        "text": "",
        "stageDirection": "",
        "takes": [],
        "selectedTakeId": None,
    }
    base_delivery = copied_base_delivery(lines, insert_index, character_id)
    if base_delivery is not None:
        line["baseDelivery"] = base_delivery
    lines.insert(insert_index, line)
    deps.write_project(project)
    return project


def _add_cue_member_locked(scene_id: str, line_id: str, request: deps.AddCueMemberRequest) -> dict[str, Any]:
    project = deps.read_project()
    scene = next((item for item in project.get("scenes", []) if item.get("id") == scene_id), None)
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found.")
    cue = deps.cue_for_line(scene, line_id)
    if not cue:
        raise HTTPException(status_code=404, detail="Dialogue line not found.")
    if not any(str(item.get("id", "")) == request.character_id for item in project.get("characters", [])):
        raise HTTPException(status_code=404, detail="Character not found.")
    if any(str(item.get("characterId", "")) == request.character_id for item in cue):
        raise HTTPException(status_code=409, detail="同じ同時発話内でキャストを重複させることはできません。")
    cue_id = deps.cue_key(cue[0]) or deps.new_id("cue")
    for item in cue:
        item["cueId"] = cue_id
        item["startOffsetSeconds"] = deps.normalize_start_offset(item.get("startOffsetSeconds"))
    member = {
        "id": deps.new_id("line"),
        "cueId": cue_id,
        "startOffsetSeconds": 0.0,
        "characterId": request.character_id,
        "text": "",
        "stageDirection": "",
        "takes": [],
        "selectedTakeId": None,
    }
    lines = scene.get("lines", [])
    member_index = lines.index(cue[-1]) + 1
    base_delivery = copied_base_delivery(lines, member_index, request.character_id)
    if base_delivery is not None:
        member["baseDelivery"] = base_delivery
    lines.insert(member_index, member)
    deps.write_project(project)
    return project
