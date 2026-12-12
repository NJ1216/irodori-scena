"""Request and row builders shared by the AI-direction prompt and patch suites."""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
from typing import Any

from server.app import AiDirectionRequest


def direction_request(**overrides: Any) -> AiDirectionRequest:
    """An Ollama-style tags request for one line; suites pass what they care about as keywords."""
    fields: dict[str, Any] = {
        "base_url": "http://127.0.0.1:11434/v1", "model": "test-model", "line_ids": ["line-a"],
        "expression_control": "tags", "emoji_expressions": False, "overwrite_existing": False, "tag_expressions": True,
    }
    fields.update(overrides)
    return AiDirectionRequest(**fields)


def direction_row(**fields: Any) -> dict[str, Any]:
    """One direction row as the prompt builder receives it; unnamed fields keep the shared defaults."""
    return {"alias": "L1", "id": "line-a", "character_id": "cast-a", "name": "彩", "text": "おはよう。",
            "rate": "未設定", "gap": "未設定", "stage": "", **fields}
