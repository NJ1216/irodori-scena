import scena_test_isolation  # noqa: F401
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException

from server.app import app as _app  # noqa: F401
from server.modules.runtime_state import SCRIPT_ASSISTANT_JOBS, SCRIPT_ASSISTANT_PROPOSALS
from server.modules.script_assistant_fitting import context_limit, fits, line_output_reservation
from server.modules import lora_resource_guard
from server.modules.script_assistant_jobs import _update as update_script_assistant_job, run_script_assistant_job
from server.modules.script_assistant_models import ScriptAssistantRequest
from server.modules.script_assistant_routes import start_script_assistant_job
from server.registry import deps


class ScriptAssistantContextScopeTests(TestCase):
    def setUp(self) -> None:
        SCRIPT_ASSISTANT_JOBS.clear()
        SCRIPT_ASSISTANT_PROPOSALS.clear()

    def test_job_uses_selected_model_context_profile_and_clears_it(self) -> None:
        project = {
            "title": "test", "characters": [{"id": "a", "name": "彩", "profile": "落ち着いている"}],
            "settings": {"speechRate": 1.2, "lineGap": 0.7},
            "scenes": [{"id": "scene-1", "title": "一", "lines": [
                {"id": "target", "characterId": "a", "text": "始めよう", "stageDirection": ""},
            ]}],
        }
        request = ScriptAssistantRequest(
            operation="rewrite", line_ids=["target"], character_ids=["a"],
            base_url="http://127.0.0.1:9999/v1", model="test-model",
        )
        job_id = "script_assistant_job_context_profile"
        SCRIPT_ASSISTANT_JOBS[job_id] = {"id": job_id, "status": "planning", "cancelRequested": False}
        observed_limits: list[int] = []

        def generate(*_args, **_kwargs):
            observed_limits.append(context_limit())
            return {"id": "group", "warnings": []}

        with (
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/script-assistant-test")),
            patch("server.modules.draft_capability.build_direction_capability_profile", return_value={
                "provider": "openai", "contextCeiling": 16384, "effectiveContext": 16384,
            }) as capability,
            patch("server.modules.script_assistant_jobs._generate_group", side_effect=generate),
        ):
            run_script_assistant_job(job_id, request, project)

        capability.assert_called_once_with(request)
        self.assertEqual(observed_limits, [16384])
        self.assertIsNone(getattr(deps.DRAFT_LLM_THREAD_CONTEXT, "capability_profile", None))

    def test_a_previous_calls_selected_tier_does_not_shrink_the_limit_of_the_next_call(self) -> None:
        # Real failure: the rewrite plan selected the 8192 tier, then the larger dialogue call was refused
        # locally ("...モデルのContext上限へ収まりません") although the card allows about 1M tokens.
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = {
            "provider": "openai", "contextCeiling": 1_000_000, "effectiveContext": 1_000_000}
        try:
            deps.prepare_draft_llm_call(SimpleNamespace(provider="openai"), system="s", user={"plan": "x" * 2000},
                                        max_tokens=1400, feature="script-assistant-rewrite-plan")
            self.assertEqual(deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile["effectiveContext"], 8192)
            self.assertEqual(context_limit(), 1_000_000)
            self.assertTrue(fits("s", {"rows": "x" * 6500}, line_output_reservation(1)))
        finally:
            deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = None

    def test_without_a_ceiling_the_selected_context_and_then_the_default_apply(self) -> None:
        try:
            deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = {"provider": "ollama", "effectiveContext": 16384}
            self.assertEqual(context_limit(), 16384)
            deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = {
                "provider": "ollama", "contextCeiling": 65536, "jobContext": 32768, "effectiveContext": 8192}
            self.assertEqual(context_limit(), 32768)
            deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = {"provider": "openai"}
            self.assertEqual(context_limit(), 4096)
        finally:
            deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = None

    def test_a_busy_runtime_is_refused_at_acceptance_with_the_ai_draft_409(self) -> None:
        request = deps.ScriptAssistantApiRequest(operation="rewrite", line_ids=["target"], character_ids=["a"])
        with (
            patch.object(lora_resource_guard, "_JOB_ID", "lora_job"),
            patch("server.modules.project_repository.read_project", return_value={}),
            patch("server.modules.script_assistant_context.prepare_script_assistant_groups", return_value=[]),
            patch("server.modules.local_llm_runtime.resolve_logical_llm_request",
                  return_value=SimpleNamespace(provider="openai", model="test-model")),
            patch("server.modules.script_assistant_routes.threading.Thread") as worker,
        ):
            with self.assertRaises(HTTPException) as raised:
                start_script_assistant_job(request)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(raised.exception.detail["code"], "lora_training_busy")
        worker.assert_not_called()
        self.assertEqual(SCRIPT_ASSISTANT_JOBS, {})

    def test_an_accepted_job_opens_its_usage_operation_and_closes_it_when_it_ends(self) -> None:
        request = deps.ScriptAssistantApiRequest(operation="rewrite", line_ids=["target"], character_ids=["a"])
        with (
            patch("server.modules.project_repository.read_project", return_value={}),
            patch("server.modules.script_assistant_context.prepare_script_assistant_groups", return_value=[]),
            patch("server.modules.local_llm_runtime.resolve_logical_llm_request",
                  return_value=SimpleNamespace(provider="openai", model="test-model")),
            patch("server.modules.script_assistant_routes.threading.Thread"),
        ):
            job_id = start_script_assistant_job(request)["id"]
        operation = next(item for item in deps.session_usage()["history"] if item["id"] == job_id)
        self.assertEqual((operation["name"], operation["status"]), ("AI台本編集", "running"))
        update_script_assistant_job(job_id, status="failed")
        operation = next(item for item in deps.session_usage()["history"] if item["id"] == job_id)
        self.assertEqual(operation["status"], "failed")

    def test_complete_rewrite_sends_every_selected_generation_candidate(self) -> None:
        characters = [
            {"id": "a", "name": "彩", "profile": "落ち着いている"},
            {"id": "b", "name": "蓮", "profile": "快活"},
            *[
                {"id": f"cast-{index}", "name": f"候補{index}", "profile": f"秘密の詳細{index}"}
                for index in range(2, 10)
            ],
        ]
        project = {
            "title": "test", "characters": characters,
            "settings": {"speechRate": 1.2, "lineGap": 0.7},
            "scenes": [{"id": "scene-1", "title": "一", "lines": [
                {"id": "one", "characterId": "a", "text": "始めよう", "stageDirection": ""},
                {"id": "two", "characterId": "b", "text": "うん", "stageDirection": ""},
            ]}],
        }
        request = ScriptAssistantRequest(
            operation="rewrite", line_ids=["one", "two"],
            character_ids=[item["id"] for item in characters], target_line_count=2,
            base_url="http://127.0.0.1:9999/v1", model="test-model",
        )
        job_id = "script_assistant_cast_scope"
        SCRIPT_ASSISTANT_JOBS[job_id] = {"id": job_id, "status": "planning", "cancelRequested": False}
        with (
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/script-assistant-test")),
            patch("server.modules.script_assistant_fitting.context_limit", return_value=32768),
            patch("server.modules.script_assistant_jobs._call", side_effect=[
                "二人の応答で到達点へ進む。", "A|別の始まり||cue=NONE\nB|応じる||cue=NONE",
            ]) as call,
        ):
            run_script_assistant_job(job_id, request, project)
        plan_user = call.call_args_list[0].kwargs["user"]
        generation_user = call.call_args_list[1].kwargs["user"]
        # The plan opens with the same group context as generation, so a provider cache can reuse it.
        self.assertEqual(plan_user["selected_casts"], generation_user["selected_casts"])
        self.assertEqual(len(plan_user["selected_casts"]), 10)
        self.assertEqual(
            {item["name"] for item in generation_user["selected_casts"]},
            {item["name"] for item in characters},
        )
        self.assertTrue(all(item["generation_candidate"] for item in generation_user["selected_casts"]))
        self.assertNotIn("original_target_rows", generation_user)
        self.assertNotIn("始めよう", str(generation_user))
