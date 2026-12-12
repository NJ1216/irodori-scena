from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import re
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import LineAssistantRequest
from server.modules.assistant_routes import _insert_generated_lines, line_assistant_completion

BAD_WORDS = re.compile(r"emoji|絵文字", re.IGNORECASE)
PROJECT = {
    "characters": [{"id": "cast-a", "name": "彩", "profile": "穏やか"}],
    "scenes": [{"id": "scene-a", "lines": [{"id": "line-a", "characterId": "cast-a", "text": "おはよう。"}]}],
}


def _request(**overrides: Any) -> LineAssistantRequest:
    fields: dict[str, Any] = {
        "base_url": "http://127.0.0.1:9999/v1", "model": "test-model", "scene_id": "scene-a",
        "character_id": "cast-a", "instruction": "一言追加する", **overrides,
    }
    return LineAssistantRequest(**fields)


def _insert(request: LineAssistantRequest, text: str, values: dict[str, str]) -> dict[str, Any]:
    raw = {"lines": [{"text": text, "direction_values": values}]}
    project = json.loads(json.dumps(PROJECT))
    with (
        patch("server.modules.project_repository.read_project", return_value=project),
        patch("server.modules.project_repository.write_project"),
    ):
        result = _insert_generated_lines(request, raw)
    return result["scenes"][0]["lines"][-1]


class LegacyLineAssistantTagsJobTests(unittest.TestCase):
    def test_tags_job_prompt_names_no_emoji_and_proposes_no_tags(self) -> None:
        captured: dict[str, Any] = {}

        def completion(*_args: Any, **kwargs: Any) -> str:
            captured.update(kwargs)
            return "LINE|はい。||tags=NONE|rate=1.00|gap=0.70|direction=静かに"

        request = _request(expression_control="tags", tag_expressions=True, emoji_expressions=True)
        with (
            patch("server.modules.project_repository.read_project", return_value=PROJECT),
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/line-assistant-v5")),
            patch("server.modules.llm_client.openai_text_completion", side_effect=completion),
        ):
            line_assistant_completion(request, refine_only=False)
        text = captured["system"] + json.dumps(captured["user"], ensure_ascii=False)
        found = BAD_WORDS.search(text)
        self.assertIsNone(found, text[max(0, found.start() - 120): found.end() + 60] if found else "")
        self.assertNotIn("表情タグ演出ルール", captured["system"])
        self.assertIn("rateは行全体の基本テンポ", captured["system"])

    def test_tags_job_strips_emoji_and_markup_from_bodies_and_applies_no_tags(self) -> None:
        line = _insert(
            _request(expression_control="tags", tag_expressions=True, emoji_expressions=True),
            "[calm]おはよう😊<whisper>ね</whisper>。", {"tags": "calm@line_start", "rate": "1.1"},
        )
        self.assertEqual(line["text"], "おはようね。")
        self.assertEqual(line["speechRate"], 1.1)

    def test_emoji_job_loses_leaked_v5_markup_only(self) -> None:
        line = _insert(_request(), "[calm]おはよう<whisper>ね</whisper>。", {"rate": "1.1"})
        self.assertEqual(line["text"], "おはようね。")


if __name__ == "__main__":
    unittest.main()
