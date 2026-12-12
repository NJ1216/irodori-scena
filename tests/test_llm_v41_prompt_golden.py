"""Characterization of the v4.1 (emoji) LLM prompt sets and parser results.

The fixture `tests/fixtures/llm-v41-prompts.json` was written once from the
unchanged v4.1 code. Stage 4 (v5 tags) must keep every value byte-identical;
a diff here is a regression to fix in code, never a reason to regenerate.
Only owner-decided changes are substituted in place: 2026-12-12 the v4.1 話速 range
0.85–1.35 became 0.70–1.35 (only that range text and value changed).
"""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import AiDirectionRequest, DraftRequest, LineAssistantRequest, ThemeSuggestionRequest
from server.modules.ai_direction_prompt import build_direction_prompt
from server.modules.assistant_routes import line_assistant_completion
from server.modules.direction_fields import (
    apply_performance_direction,
    parse_direction_values,
    performance_direction_policy,
    performance_direction_prompt_rules,
)
from server.modules.draft_dialogue import generate_draft_dialogue
from server.modules.llm_expression_prompts import draft_expression_guidance
from server.modules.llm_expression_prompts import EMOJI_PERFORMANCE_RULEBOOK, emoji_annotation_schema
from server.modules.llm_response_formatters import parse_generated_lines
from server.modules.script_assistant_cast_composition import restore_cast_composition_emojis
from server.modules.script_assistant_models import ScriptAssistantRequest
from server.modules.script_assistant_prompt import _system_prompt
from server.modules.suggestions import suggest_theme_completion

FIXTURE = Path(__file__).parent / "fixtures" / "llm-v41-prompts.json"
EMOJIS = ["😊", "😭", "🤭", "⏩", "🐢"]
CAST_SETTINGS = {"cast-a": {"emoji_expressions": True}, "cast-b": {"emoji_expressions": False}}
ROWS = [
    {"alias": "L1", "id": "line-a", "character_id": "cast-a", "name": "彩", "text": "おはようございます。",
     "rate": "未設定", "gap": "未設定", "stage": "", "emoji_allowed": True},
    {"alias": "L2", "id": "line-b", "character_id": "cast-b", "name": "葵", "text": "今日は雨ですね。",
     "rate": 1.1, "gap": 0.5, "stage": "小声で", "emoji_allowed": False},
    {"alias": "L3", "id": "line-c", "character_id": "cast-a", "name": "彩", "text": "傘を持って行きましょう。",
     "rate": "未設定", "gap": "未設定", "stage": "", "emoji_allowed": True},
]
CAST_CONTEXT = [{"alias": "A", "name": "彩"}, {"alias": "B", "name": "葵"}]
BASE = {"base_url": "http://127.0.0.1:9999/v1", "model": "test-model"}
CANNED = [
    "LINE|おはよう。||emoji=😊@おはよう|rate=1.10|gap=0.60|direction=明るく",
    "LINE|ありがとう。|微笑む|1.2|0.7|😊:before_phrase:ありがとう",
    "LINE|おはよう。||emoji=😊@おは",
    "LINE|こんにちは、||emoji=😊@こんにちは|rate=1.1|gap=0.",
    "LINE|ありがとう。||rate=1.1|gap=0.5|direction=穏やかに 😊@ありがとう",
    "LINE|はい。||emoji=NONE|rate=1.00|gap=0.70|direction=静かに\nLINE|いいえ。||emoji=🤭@いいえ|rate=x|gap=0.7|direction=",
    '[{"text": "やあ", "speech_rate": 1.2, "gap_seconds": 0.7, "emoji_annotations": [{"emoji": "😭", "placement": "line_start"}]}]',
    "説明です。\nLINE|[EMOJI_1]ごめんね[EMOJI_2]。||emoji=😭@ごめん;🐢@ね|rate=0.9|gap=1.0|direction=悲しげに|cue=SIM:S1",
]


class _Captured(BaseException):
    pass


def _direction_request(**overrides: Any) -> AiDirectionRequest:
    return AiDirectionRequest(
        line_ids=["line-a", "line-b", "line-c"], cast_settings=CAST_SETTINGS, allowed_emojis=EMOJIS, **overrides,
    )


def _draft_request(**overrides: Any) -> DraftRequest:
    fields: dict[str, Any] = {"cast_settings": CAST_SETTINGS, "emoji_expressions": True, **overrides}
    return DraftRequest(
        **BASE, character_ids=["cast-a", "cast-b"], target_minutes=1, theme="雨の朝の挨拶を描く短い場面です。",
        allowed_emojis=EMOJIS, **fields,
    )


def _line_request() -> LineAssistantRequest:
    return LineAssistantRequest(
        **BASE, scene_id="scene-a", character_id="cast-a", instruction="一言追加する", emoji_expressions=True,
    )


def _script_request(operation: str) -> ScriptAssistantRequest:
    target = {"scene_id": "scene-a"} if operation == "insert" else {"line_ids": ["line-a", "line-b"]}
    return ScriptAssistantRequest(
        **BASE, operation=operation, character_ids=["cast-a", "cast-b"], cast_settings=CAST_SETTINGS,
        emoji_expressions=True, allowed_emojis=EMOJIS, instruction="雨の朝らしくする", **target,
    )


def _direction() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for order in ("production", "cache-first"):
        system, user = build_direction_prompt(
            _direction_request(overwrite_existing=True), ROWS, [], [], CAST_CONTEXT, benchmark_prompt_order=order)
        out[order.replace("-", "_")] = {"emoji_on": {"system": system, "user": user}}
    for name, overrides in (
        ("emoji_off", {"emoji_expressions": False, "overwrite_existing": True}),
        ("no_overwrite", {"overwrite_existing": False}),
    ):
        system, user = build_direction_prompt(
            _direction_request(**overrides), ROWS, ROWS[:1], ROWS[2:], CAST_CONTEXT, benchmark_prompt_order="cache-first")
        out["cache_first"][name] = {"system": system, "user": user}
    return out


def _draft_dialogue() -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def capture(_request: Any, **kwargs: Any) -> Any:
        captured.update(system=kwargs["system"], user=kwargs["user"])
        raise _Captured

    result: dict[str, Any] = {}
    for mode, schema in (("schema", True), ("pipe", False)):
        with (
            patch("server.modules.draft_dialogue._schema_stream_enabled", return_value=schema),
            patch("server.modules.llm_completion_service.complete_records", side_effect=capture),
        ):
            try:
                generate_draft_dialogue(
                    _draft_request(),
                    cast_context=[{"cast": "A", "name": "彩", "preferences": {"emoji": "許可", "priority": "main"}},
                                  {"cast": "B", "name": "葵", "preferences": {"emoji": "禁止", "priority": "standard"}}],
                    plan={"story_bible": "雨の朝", "chapters": []},
                    chapter={"title": "導入", "beats": ["C1|挨拶する"]},
                    chapter_index=0, requested_characters=120, remaining_characters=120,
                    accepted_dialogue={"lines": []}, continuity_state="", token_budget=2048,
                    cast_alias_by_id={"cast-a": "A", "cast-b": "B"},
                )
            except _Captured:
                pass
        result[mode] = dict(captured)
    return result


def _assistant_calls() -> dict[str, Any]:
    captured: list[dict[str, Any]] = []

    def completion(*_args: Any, **kwargs: Any) -> str:
        captured.append({"system": kwargs["system"], "user": kwargs["user"]})
        return "LINE|はい。|うなずく|1.2|0.7|NONE\nLINE|ええ。|うなずく|1.2|0.7|NONE"

    project = {
        "characters": [{"id": "cast-a", "name": "彩", "profile": "穏やか",
                        "profileDetails": {"relationships": "友人", "castRelations": {}}}],
        "scenes": [{"id": "scene-a", "lines": [{"id": "line-a", "characterId": "cast-a", "text": "おはよう。"}]}],
    }
    with (
        patch("server.modules.project_repository.read_project", return_value=project),
        patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/scena-golden")),
        patch("server.modules.llm_client.openai_text_completion", side_effect=completion),
    ):
        line_assistant_completion(_line_request(), refine_only=False)
        theme = ThemeSuggestionRequest(
            **BASE, character_ids=["cast-a"], theme="雨の駅で再会する。", target_minutes=3, cast_settings=CAST_SETTINGS)
        suggest_theme_completion(theme)
    return {"line_assistant": {"messages": captured[:1]}, "theme_suggestion": {"messages": captured[1:2]}}


def _call(function: Any, *args: Any) -> Any:
    try:
        return function(*args)
    except Exception as error:  # characterization records failures too
        return {"error": type(error).__name__}


def _parsers() -> list[dict[str, Any]]:
    policy = performance_direction_policy(_direction_request(overwrite_existing=True))
    row = {"text": "ありがとう。おはようございます。"}
    table = []
    for raw in CANNED:
        values = parse_direction_values(raw)
        table.append({
            "raw": raw,
            "parse_generated_lines": _call(parse_generated_lines, raw),
            "parse_direction_values": values,
            "apply_performance_direction": _call(lambda: apply_performance_direction(policy, row, values, character_id="cast-a")),
            "restore_cast_composition_emojis": _call(restore_cast_composition_emojis, raw, "😊おはよう😭。"),
        })
    return table


def build_golden() -> dict[str, Any]:
    direction = _direction()
    assistant = _assistant_calls()
    return json.loads(json.dumps({
        "direction": direction,
        "performance_rules": {
            "draft": performance_direction_prompt_rules(performance_direction_policy(_draft_request())),
            "direction": performance_direction_prompt_rules(performance_direction_policy(_direction_request())),
            "line": performance_direction_prompt_rules(performance_direction_policy(_line_request())),
        },
        "emoji_annotation_schema": emoji_annotation_schema(),
        "rulebook": EMOJI_PERFORMANCE_RULEBOOK,
        "draft_expression_guidance": {
            "on": list(draft_expression_guidance(_draft_request(cast_settings={}))),
            "off": list(draft_expression_guidance(_draft_request(cast_settings={}, emoji_expressions=False))),
        },
        "draft_dialogue": {"messages": _draft_dialogue()},
        "script_assistant": {
            operation.replace("-", "_"): _system_prompt(_script_request(operation), {"fixed": False})
            for operation in ("insert", "rewrite", "paraphrase", "cast-compose")
        },
        **assistant,
        "parsers": _parsers(),
    }, ensure_ascii=False, default=sorted))


class LlmV41PromptGoldenTests(unittest.TestCase):
    maxDiff = None

    def test_prompt_sets_and_parsers_match_the_pinned_fixture(self) -> None:
        expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
        actual = build_golden()
        self.assertEqual(sorted(actual), sorted(expected))
        for key in expected:
            with self.subTest(key=key):
                self.assertEqual(actual[key], expected[key])


if __name__ == "__main__":
    unittest.main()
