from __future__ import annotations

import scena_test_isolation  # noqa: F401
import itertools
import unittest
from pathlib import Path
from unittest.mock import patch

from server.app import (
    DRAFT_JOBS,
    DRAFT_JOBS_LOCK,
    DRAFT_PROGRESS_CONTEXT,
    DRAFT_PROGRESS_DIALOGUE_START,
    DRAFT_PROGRESS_PLANNING,
    DraftRequest,
    draft_dialogue_loop_reason,
    draft_dialogue_overall_progress,
    draft_performance_overall_progress,
    run_draft_job,
)
from server.modules.draft_scene_settlement import ENDING_SHORT_REFUNDS


class DraftJobsTests(unittest.TestCase):
    def setUp(self):
        # These cases exercise the hierarchical pipeline (planning, then dialogue packets) with short targets, which
        # would otherwise take the one-call short-draft path (tests/test_draft_single_stage.py covers that path).
        hierarchical = patch("server.modules.draft_forward_job.single_stage_eligible", return_value=False)
        hierarchical.start()
        self.addCleanup(hierarchical.stop)

    def test_stream_loop_detection_allows_one_silence_but_stops_a_loop(self) -> None:
        one = "::LINE cast-a\nTEXT|……。\n::END"
        self.assertIsNone(draft_dialogue_loop_reason(one))
        repeated = "\n".join(one for _ in range(12))
        self.assertIsNotNone(draft_dialogue_loop_reason(repeated))
        current_protocol_loop = "\n".join("B|……。" for _ in range(12))
        self.assertIsNotNone(draft_dialogue_loop_reason(current_protocol_loop))

    def test_job_keeps_short_output_at_the_finite_dialogue_budget(self) -> None:
        job_id = "draft_job_short_output_test"
        request = DraftRequest(
            base_url="http://127.0.0.1:9999/v1",
            model="test-model",
            character_ids=["cast-a"],
            target_minutes=1,
            speech_rate=0.6,
            theme="不足文字数を確認するテストです。",
        )
        characters = [{"id": "cast-a", "name": "A", "profileDetails": {}}]
        with DRAFT_JOBS_LOCK:
            DRAFT_JOBS[job_id] = {
                "id": job_id,
                "status": "planning",
                "cancelRequested": False,
                "overallProgress": 0.0,
                "generatedCharacters": 0,
                "chunks": [],
                "appendedLines": 0,
                "estimatedSeconds": 0,
            }
        calls = itertools.count(1)

        def short_dialogue(*_args, **_kwargs):
            number = next(calls)
            return ({"lines": [{"character_id": "A", "text": f"短い台詞{number}です。"}]}, None)

        try:
            with (
                patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp")),
                patch("server.modules.draft_algorithms.safe_draft_chapter_characters", return_value=1_000),
                patch(
                    "server.modules.draft_planning.create_draft_plan",
                    autospec=True,
                    return_value={"title": "不足", "chapters": [{"title": "一章"}]},
                ),
                patch("server.modules.draft_dialogue.generate_draft_dialogue", side_effect=short_dialogue),
                patch("server.modules.draft_algorithms.has_excessive_draft_repetition", return_value=False),
                patch(
                    "server.modules.draft_algorithms.remove_repeated_draft_dialogue",
                    side_effect=lambda dialogue, _prior: (dialogue, 0),
                ),
                patch("server.modules.draft_performance.direct_draft_performance", return_value=[{
                    "id": "scene-short", "title": "一章", "lines": [{"id": "line-short", "characterId": "cast-a",
                    "text": "短い台詞", "takes": [], "selectedTakeId": None}],
                }]) as performance,
                patch("server.modules.project_repository.read_project", return_value={"title": "", "scenes": []}),
                patch("server.modules.project_repository.write_project"),
            ):
                run_draft_job(job_id, request, characters)
            with DRAFT_JOBS_LOCK:
                job = DRAFT_JOBS[job_id]
            # The planned cap is 5; each short ending response with new lines is continued without using up an
            # attempt and raises the cap by one, at most ENDING_SHORT_REFUNDS times per job (docs/notes/
            # ai-draft-pipeline.md, short endings). Here: 2 middle calls, then 4 uncounted continuations and the
            # ending's 2 attempts, 8 calls under the grown cap of 9, which the progress view is shown.
            used = next(calls) - 1
            self.assertEqual(used, 8)
            self.assertLessEqual(used, 5 + ENDING_SHORT_REFUNDS)
            self.assertEqual(job["predictedCalls"], 2)
            self.assertEqual(job["plannedDialogueCalls"], 5 + ENDING_SHORT_REFUNDS)
            self.assertEqual(job["hardCallCap"], job["plannedDialogueCalls"])
            self.assertEqual(job["status"], "completed")
            self.assertFalse(job["targetReached"])
            self.assertFalse(job["lengthAccepted"])
            self.assertIn("incomplete_developments", job["partialReason"])
            performance.assert_called_once()
        finally:
            with DRAFT_JOBS_LOCK:
                DRAFT_JOBS.pop(job_id, None)

    def test_job_does_not_turn_an_unusable_dialogue_response_into_a_format_retry(self) -> None:
        job_id = "draft_job_unusable_output_test"
        request = DraftRequest(
            base_url="http://127.0.0.1:9999/v1",
            model="test-model",
            character_ids=["cast-a"],
            target_minutes=1,
            theme="形式不一致を再試行しないテストです。",
        )
        characters = [{"id": "cast-a", "name": "A", "profileDetails": {}}]
        with DRAFT_JOBS_LOCK:
            DRAFT_JOBS[job_id] = {
                "id": job_id,
                "status": "planning",
                "cancelRequested": False,
                "overallProgress": 0.0,
                "generatedCharacters": 0,
                "chunks": [],
                "appendedLines": 0,
                "estimatedSeconds": 0,
            }
        try:
            with (
                patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp")),
                patch("server.modules.draft_algorithms.safe_draft_chapter_characters", return_value=1_000),
                patch(
                    "server.modules.draft_planning.create_draft_plan",
                    autospec=True,
                    return_value={"title": "不一致", "chapters": [{"title": "一章"}]},
                ),
                patch(
                    "server.modules.draft_dialogue.generate_draft_dialogue",
                    return_value=({"lines": []}, None),
                ) as dialogue,
                patch("server.modules.draft_performance.direct_draft_performance") as performance,
            ):
                run_draft_job(job_id, request, characters)
            self.assertEqual(dialogue.call_count, 2)
            # Coverage and ending own different sources; neither is a format retry.
            self.assertNotEqual(dialogue.call_args_list[0].kwargs["chapter"],
                                dialogue.call_args_list[1].kwargs["chapter"])
            performance.assert_not_called()
            with DRAFT_JOBS_LOCK:
                self.assertEqual(DRAFT_JOBS[job_id]["status"], "failed")
                self.assertEqual(DRAFT_JOBS[job_id]["failureCode"], "draft_no_usable_output")
        finally:
            with DRAFT_JOBS_LOCK:
                DRAFT_JOBS.pop(job_id, None)

    def test_job_keeps_short_valid_responses_without_exceeding_call_budget(self) -> None:
        job_id = "draft_job_continuation_target_test"
        request = DraftRequest(
            base_url="http://127.0.0.1:9999/v1",
            model="test-model",
            character_ids=["cast-a"],
            target_minutes=1,
            speech_rate=0.6,
            theme="継続生成を確認するテストです。",
        )
        characters = [{"id": "cast-a", "name": "A", "profileDetails": {}}]
        with DRAFT_JOBS_LOCK:
            DRAFT_JOBS[job_id] = {
                "id": job_id,
                "status": "planning",
                "cancelRequested": False,
                "overallProgress": 0.0,
                "generatedCharacters": 0,
                "chunks": [],
                "appendedLines": 0,
                "estimatedSeconds": 0,
                "performanceTextCorrections": 0,
            }
        calls = itertools.count(1)

        def short_dialogue(*_args, **_kwargs):
            number = next(calls)
            return (
                {
                    "lines": [
                        {
                            "character_id": "A",
                            "text": f"第{number}回の続きとして新しい出来事を丁寧に語ります。" + "あ" * 45,
                        }
                    ]
                },
                None,
            )

        def performance(*_args, **kwargs):
            index = kwargs["chapter_index"]
            return [
                {
                    "id": f"scene-{index}",
                    "title": "一章",
                    "lines": [
                        {
                            "id": "line-1",
                            "characterId": "cast-a",
                            "text": "確定済み台詞",
                            "stageDirection": "自然に話す",
                            "speechRate": 1.0,
                            "gapSeconds": 0.7,
                            "takes": [],
                            "selectedTakeId": None,
                        }
                    ],
                }
            ]

        try:
            with (
                patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp")),
                patch("server.modules.draft_algorithms.safe_draft_chapter_characters", return_value=1_000),
                patch(
                    "server.modules.draft_planning.create_draft_plan",
                    autospec=True,
                    return_value={"title": "継続", "chapters": [{"title": "一章"}]},
                ),
                patch("server.modules.draft_dialogue.generate_draft_dialogue", side_effect=short_dialogue),
                patch("server.modules.draft_algorithms.has_excessive_draft_repetition", return_value=False),
                patch(
                    "server.modules.draft_algorithms.remove_repeated_draft_dialogue",
                    side_effect=lambda dialogue, _prior: (dialogue, 0),
                ),
                patch("server.modules.draft_performance.direct_draft_performance", side_effect=performance),
                patch("server.modules.project_repository.read_project", return_value={"title": "", "scenes": []}),
                patch("server.modules.project_repository.write_project"),
            ):
                run_draft_job(job_id, request, characters)
            with DRAFT_JOBS_LOCK:
                job = DRAFT_JOBS[job_id]
            self.assertEqual(job["status"], "completed", job)
            self.assertLessEqual(next(calls) - 1, job["plannedDialogueCalls"])
            self.assertEqual(job["predictedCalls"], 2)
            # One short ending response is continued without using up an attempt, which raises the planned cap of 5
            # by one (at most ENDING_SHORT_REFUNDS per job; docs/notes/ai-draft-pipeline.md, short endings).
            self.assertEqual(job["plannedDialogueCalls"], 6)
            self.assertEqual(job["hardCallCap"], job["plannedDialogueCalls"])
            self.assertFalse(job["lengthAccepted"])
            self.assertIn("incomplete_developments", job["partialReason"])
        finally:
            with DRAFT_JOBS_LOCK:
                DRAFT_JOBS.pop(job_id, None)

    def test_whole_job_progress_never_resets_between_phases(self) -> None:
        dialogue = [
            draft_dialogue_overall_progress(0, 4_000),
            draft_dialogue_overall_progress(2_000, 4_000),
            draft_dialogue_overall_progress(4_000, 4_000),
            draft_dialogue_overall_progress(6_000, 4_000),
        ]
        performance = [
            draft_performance_overall_progress(0, 4),
            draft_performance_overall_progress(2, 4),
            draft_performance_overall_progress(4, 4),
        ]
        progress = [0.0, DRAFT_PROGRESS_CONTEXT, DRAFT_PROGRESS_PLANNING] + dialogue + performance
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(DRAFT_PROGRESS_CONTEXT, 10.0)
        self.assertEqual(DRAFT_PROGRESS_PLANNING, 20.0)
        self.assertEqual(dialogue[0], DRAFT_PROGRESS_DIALOGUE_START)
        self.assertEqual(dialogue[-1], 90.0)
        self.assertEqual(performance[0], 95.0)
        self.assertEqual(performance[-1], 99.0)
