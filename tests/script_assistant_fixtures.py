"""Line, project and request builders shared by the script-assistant context and job suites."""

from __future__ import annotations

import scena_test_isolation  # noqa: F401

from server.app import app as _app  # noqa: F401
from server.modules.script_assistant_models import ScriptAssistantRequest


def line(line_id: str, cast: str, text: str | None = None, **extra):
    return {"id": line_id, "characterId": cast, "text": text or line_id, "stageDirection": "",
            "takes": [], "selectedTakeId": None, **extra}


def project(*scenes):
    return {
        "title": "test", "characters": [
            {"id": "a", "name": "彩", "profile": "落ち着いている"},
            {"id": "b", "name": "蓮", "profile": "快活"},
        ],
        "settings": {"speechRate": 1.2, "lineGap": 0.7}, "scenes": list(scenes),
    }


def request(operation="rewrite", line_ids=None, **extra):
    character_ids = extra.pop("character_ids", ["a", "b"])
    scene_id = extra.pop("scene_id", "scene-1" if operation == "insert" else "")
    return ScriptAssistantRequest(
        operation=operation, line_ids=["target"] if line_ids is None else line_ids, character_ids=character_ids,
        scene_id=scene_id,
        base_url="http://127.0.0.1:9999/v1", model="test-model", **extra,
    )
