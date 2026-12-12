"""The expression generation (emoji or tags) is decided once, by the server, at job start."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.app import AiDirectionRequest, DraftRequest, LineAssistantRequest, app
from server.modules import runtime_state
from server.modules.direction_fields import performance_direction_policy
from server.modules.llm_expression_mode import (
    current_expression_control,
    tag_enabled_for_cast,
    with_expression_control,
)
from server.modules.models import AiJobRequest, DraftCastSettings, ThemeSuggestionRequest
from server.modules.public_llm_models import (
    AiJobApiRequest, DraftApiRequest, LineAssistantApiRequest, ScriptAssistantApiRequest, ThemeSuggestionApiRequest,
)
from server.modules.script_assistant_models import ScriptAssistantRequest

CAPS = "server.modules.tts_registry.selected_model_capabilities"
V5 = {"expressionControl": "tags"}
V41 = {"expressionControl": "emoji"}


class ExpressionModeTests(unittest.TestCase):
    def test_generation_is_read_from_the_selected_model(self) -> None:
        for capabilities, expected in ((None, "emoji"), ({}, "emoji"), (V41, "emoji"), (V5, "tags")):
            with self.subTest(capabilities=capabilities), patch(CAPS, return_value=capabilities):
                self.assertEqual(current_expression_control(), expected)

    def test_with_expression_control_copies_the_request(self) -> None:
        request = DraftRequest(character_ids=["a"], target_minutes=1, theme="t")
        with patch(CAPS, return_value=V5):
            marked = with_expression_control(request)
        self.assertEqual((request.expression_control, marked.expression_control), ("emoji", "tags"))

    def test_tag_switch_defaults_off_everywhere(self) -> None:
        self.assertFalse(DraftCastSettings().tag_expressions)
        self.assertFalse(DraftRequest(character_ids=["a"], target_minutes=1, theme="t").tag_expressions)
        self.assertFalse(AiDirectionRequest(line_ids=["l"]).tag_expressions)
        self.assertFalse(AiDirectionRequest(line_ids=["l"]).remove_tag_expressions)
        self.assertFalse(AiJobRequest(mode="direction", line_ids=["l"], speech_rate=True).tag_expressions)
        self.assertFalse(LineAssistantRequest(scene_id="s", character_id="a", instruction="ab").tag_expressions)
        self.assertEqual(ThemeSuggestionRequest(character_ids=["a"]).expression_control, "emoji")

    def test_direction_tag_items_count_and_conflict(self) -> None:
        only_tags = AiDirectionRequest(
            line_ids=["l"], emoji_expressions=False, speech_rate=False, gap_seconds=False,
            stage_direction=False, tag_expressions=True,
        )
        self.assertTrue(only_tags.tag_expressions)
        with self.assertRaises(ValueError):
            AiDirectionRequest(line_ids=["l"], tag_expressions=True, remove_tag_expressions=True)
        with self.assertRaises(ValueError):
            AiDirectionRequest(
                line_ids=["l"], emoji_expressions=False, speech_rate=False, gap_seconds=False, stage_direction=False,
            )

    def test_tag_switch_is_per_cast_with_request_level_fallback(self) -> None:
        request = DraftRequest(
            character_ids=["a", "b"], target_minutes=1, theme="t", tag_expressions=True,
            cast_settings={"a": DraftCastSettings(tag_expressions=False)}, expression_control="tags",
        )
        self.assertFalse(tag_enabled_for_cast(request, "a"))
        self.assertTrue(tag_enabled_for_cast(request, "b"))
        emoji_job = request.model_copy(update={"expression_control": "emoji"})
        self.assertFalse(tag_enabled_for_cast(emoji_job, "b"))

    def test_policy_of_a_tags_job_carries_no_emoji(self) -> None:
        request = DraftRequest(
            character_ids=["a", "b"], target_minutes=1, theme="t", emoji_expressions=True, expression_control="tags",
            cast_settings={"a": DraftCastSettings(emoji_expressions=True, tag_expressions=True)},
        )
        policy = performance_direction_policy(request)
        self.assertEqual(policy.expression_control, "tags")
        self.assertFalse(policy.emoji)
        self.assertEqual(policy.allowed_emojis, frozenset())
        self.assertEqual(policy.emoji_enabled_by_cast, {"a": False, "b": False})
        self.assertEqual(policy.tag_kinds_by_cast, {"a": frozenset({"expression"}), "b": frozenset()})

    def test_policy_of_an_emoji_job_carries_no_tags(self) -> None:
        request = DraftRequest(
            character_ids=["a"], target_minutes=1, theme="t", emoji_expressions=True, tag_expressions=True,
        )
        policy = performance_direction_policy(request)
        self.assertEqual(policy.expression_control, "emoji")
        self.assertTrue(policy.emoji)
        self.assertEqual(policy.tag_kinds_by_cast, {"a": frozenset()})


class ExpressionModeRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(runtime_state, "DRAFT_JOBS", {}))
        self.enterContext(patch("server.modules.project_repository.read_project", return_value={
            "title": "", "characters": [{"id": "cast-1", "name": "彩"}],
        }))
        self.enterContext(patch("server.modules.project_lines.find_character", return_value={"id": "cast-1", "name": "彩"}))
        self.enterContext(patch("server.modules.local_llm_runtime.resolve_logical_llm_request", side_effect=lambda r: r))
        self.client = TestClient(app, raise_server_exceptions=False)

    def start(self, payload: dict, worker: str) -> tuple[dict, list]:
        received: list = []
        ready, release = Event(), Event()

        def stub(_job_id, request, *_rest):
            received.append(request)
            ready.set()
            release.wait(2)

        self.enterContext(patch(worker, side_effect=stub))
        response = self.client.post("/api/ai/jobs", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(ready.wait(2))
        self.release = release
        return response.json(), received

    def test_job_records_and_keeps_its_start_generation(self) -> None:
        payloads = (
            ({"mode": "draft", "character_ids": ["cast-1"], "theme": "自己紹介"}, "server.modules.draft_jobs.run_draft_job"),
            ({"mode": "direction", "line_ids": ["l1"], "direction_speech_rate": True}, "server.modules.ai_direction.run_ai_direction"),
        )
        for payload, worker in payloads:
            with self.subTest(mode=payload["mode"]):
                with patch(CAPS, return_value=V5):
                    job, received = self.start(payload, worker)
                    self.assertEqual(runtime_state.DRAFT_JOBS[job["id"]]["expressionControl"], "tags")
                with patch(CAPS, return_value=V41):
                    self.assertEqual(current_expression_control(), "emoji")
                    self.assertEqual(received[0].expression_control, "tags")
                    self.assertEqual(runtime_state.DRAFT_JOBS[job["id"]]["expressionControl"], "tags")
                self.release.set()
                runtime_state.DRAFT_JOBS.clear()

    def test_no_selection_records_emoji(self) -> None:
        with patch(CAPS, return_value=None):
            job, received = self.start(
                {"mode": "direction", "line_ids": ["l1"], "direction_speech_rate": True}, "server.modules.ai_direction.run_ai_direction",
            )
        self.assertEqual(runtime_state.DRAFT_JOBS[job["id"]]["expressionControl"], "emoji")
        self.assertEqual(received[0].expression_control, "emoji")
        self.release.set()

    def test_public_api_rejects_a_client_sent_generation(self) -> None:
        with patch("server.modules.draft_jobs.run_draft_job") as draft:
            for extra in ({"mode": "draft", "character_ids": ["cast-1"], "theme": "自己紹介"},
                          {"mode": "direction", "line_ids": ["l1"], "direction_speech_rate": True}):
                response = self.client.post("/api/ai/jobs", json={**extra, "expression_control": "tags"})
                self.assertEqual(response.status_code, 422, response.text)
            draft.assert_not_called()
        response = self.client.post("/api/lines/assistant/jobs", json={
            "operation": "rewrite", "line_ids": ["l1"], "character_ids": ["cast"], "expression_control": "tags",
        })
        self.assertEqual(response.status_code, 422, response.text)
        schemas = app.openapi()["components"]["schemas"]
        for name in ("AiJobApiRequest", "ScriptAssistantApiRequest", "LineAssistantApiRequest"):
            self.assertNotIn("expression_control", schemas[name]["properties"], name)
            self.assertIn("tag_expressions", schemas[name]["properties"], name)
        for model in (AiJobApiRequest, DraftApiRequest, LineAssistantApiRequest,
                      ScriptAssistantApiRequest, ThemeSuggestionApiRequest):
            self.assertNotIn("expression_control", model.model_fields, model.__name__)

    def test_script_assistant_job_records_generation(self) -> None:
        seen: list = []
        done = Event()

        def stub(_job_id, request, _project):
            seen.append(request)
            done.set()

        with (
            patch(CAPS, return_value=V5),
            patch("server.modules.script_assistant_context.prepare_script_assistant_groups"),
            patch("server.modules.script_assistant_jobs.run_script_assistant_job", side_effect=stub),
            patch.object(runtime_state, "SCRIPT_ASSISTANT_JOBS", {}),
        ):
            response = self.client.post("/api/lines/assistant/jobs", json={
                "operation": "rewrite", "line_ids": ["l1"], "character_ids": ["cast-1"],
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(done.wait(2))
            job = next(iter(runtime_state.SCRIPT_ASSISTANT_JOBS.values()))
            self.assertEqual(job["expressionControl"], "tags")
        self.assertIsInstance(seen[0], ScriptAssistantRequest)
        self.assertEqual(seen[0].expression_control, "tags")

    def test_suggest_v2_reads_the_generation(self) -> None:
        seen: list = []

        def complete(request, **_kwargs):
            seen.append(request)
            raise RuntimeError("stop")

        groups = [{}]
        with (
            patch(CAPS, return_value=V5),
            patch("server.modules.project_repository.read_project", return_value={"characters": []}),
            patch("server.modules.script_assistant_context.prepare_script_assistant_groups", return_value=groups),
            patch("server.modules.script_assistant_context.script_assistant_context", return_value={
                "recentRows": [], "selectedRows": [], "followingRows": []}),
            patch("server.modules.llm_completion_service.complete_records", side_effect=complete),
        ):
            self.client.post("/api/lines/assistant/suggest-v2", json={
                "operation": "rewrite", "line_ids": ["l1"], "character_ids": ["cast-1"],
            })
        self.assertEqual(seen[0].expression_control, "tags")

    def test_public_job_views_hide_the_generation(self) -> None:
        from server.modules.draft_job_state import public_draft_job
        from server.modules.script_assistant_jobs import public_script_assistant_job

        for view in (public_draft_job, public_script_assistant_job):
            self.assertNotIn("expressionControl", view({"id": "j", "status": "planning", "expressionControl": "tags"}))

    def test_tags_draft_performance_pass_carries_no_emoji(self) -> None:
        from server.modules.draft_performance import _direction_request

        draft = DraftRequest(
            character_ids=["a", "b"], target_minutes=1, theme="t", emoji_expressions=True, tag_expressions=True,
            expression_control="tags", cast_settings={"a": DraftCastSettings(emoji_expressions=True, tag_expressions=True)},
        )
        direction = _direction_request(draft)
        self.assertEqual(direction.expression_control, "tags")
        self.assertTrue(direction.tag_expressions)
        self.assertTrue(direction.cast_settings["a"].tag_expressions)
        policy = performance_direction_policy(direction)
        self.assertFalse(policy.emoji)
        self.assertEqual(policy.allowed_emojis, frozenset())
        self.assertEqual(policy.tag_kinds_by_cast["a"], frozenset({"expression"}))

    def test_emoji_helpers_are_false_on_tags_jobs_only(self) -> None:
        from server.modules.direction_fields import emoji_enabled_for_cast, emoji_enabled_for_request

        draft = DraftRequest(character_ids=["a"], target_minutes=1, theme="t", emoji_expressions=True)
        self.assertTrue(emoji_enabled_for_cast(draft, "a") and emoji_enabled_for_request(draft))
        tags = draft.model_copy(update={"expression_control": "tags"})
        self.assertFalse(emoji_enabled_for_cast(tags, "a") or emoji_enabled_for_request(tags))

    def test_theme_request_has_no_tag_flag_error(self) -> None:
        self.assertFalse(tag_enabled_for_cast(ThemeSuggestionRequest(character_ids=["a"], expression_control="tags"), "a"))


if __name__ == "__main__":
    unittest.main()
