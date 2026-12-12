"""Two regressions of the paid Anthropic experiment (docs/notes/ai-draft-pipeline.md, 2026-12-11), replayed from the
recorded Claude Sonnet 5.5 jobs in tests/fixtures/draft-sonnet-single-stage-and-batch.json.

Five minutes in one call: the model wrote as many lines as the call recommended (35 and 34 of 34) but lines of about
28.5 characters, so the drafts ended at 996 and 980 of 1,520 characters, 214 s and 206 s against the 250-350 s band
(ai_job_00e574bf2108, ai_job_d741e4a85df6). The call's output was also cut from its reservation to 5,531 tokens.

Thirty minutes: the run grew its batch 1, 2, 3, 4, 5 and its sixth call asked for six scenes, yet the plan said 23 calls:
the learned batch was the 20th percentile of every recorded call, and the first call and the ending are always alone."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import draft_schedule
from server.modules.draft_capability import prepare_draft_llm_call
from server.modules.draft_dialogue import generate_draft_dialogue
from server.modules.draft_dialogue_job import DraftDialogueRun
from server.modules.draft_dialogue_prompt import dialogue_expression, dialogue_user_message
from server.modules.draft_single_stage import SINGLE_STAGE_LINE_CHARACTERS, single_stage_line_characters, single_stage_plan
from server.modules.export_estimates import draft_playback_seconds
from server.registry import deps

RECORD = json.loads((Path(__file__).parent / "fixtures" / "draft-sonnet-single-stage-and-batch.json").read_text("utf-8"))
SINGLE, THIRTY = RECORD["singleStage"], RECORD["thirtyMinute"]
ALIASES = {"cast-a": "A", "cast-b": "B"}


def _request(minutes: float) -> deps.DraftRequest:
    return deps.DraftRequest(base_url="https://api.anthropic.com/v1", provider="openai", model="claude-sonnet-5-5",
                             character_ids=list(ALIASES), target_minutes=minutes, theme="再会", expression_control="tags")


def _scene(lines: list[dict], count: int) -> list[dict]:
    """The recorded lines (as written: text, rate, gap), repeated in order up to count lines."""
    rows = [{"text": row["text"], "speechRate": row["rate"], "gapSeconds": row["gap"]} for row in lines]
    return [{"lines": [rows[index % len(rows)] for index in range(count)]}]


def _recommended_lines(minutes: float, target: int) -> int:
    request = _request(minutes)
    user = dialogue_user_message(
        request, dialogue_expression(request, ALIASES), cast_context=[], plan=single_stage_plan(request),
        packet_chapters=[], requested_characters=target, remaining_characters=target, accepted_dialogue={"lines": []},
        continuity_state="", completion_ledger=None, cast_alias_by_id=ALIASES, source_targets={"D1.1": target},
        assumed_line_characters=single_stage_line_characters(minutes))
    return user["sections"][-1]["current_request"]["recommended_new_line_count"]


class FiveMinuteSingleStageLengthTests(unittest.TestCase):
    def test_the_recorded_drafts_wrote_the_recommended_line_count_with_short_lines(self) -> None:
        for job, data in SINGLE["jobs"].items():
            lines = data["lines"]
            self.assertLessEqual(abs(len(lines) - SINGLE["recommendedLines"]), 1, job)
            self.assertLess(sum(len(row["text"]) for row in lines) / len(lines), 30, job)
            self.assertLess(draft_playback_seconds(_scene(lines, len(lines)), {}), 250, job)  # 214.3 s and 206.4 s
        for case in SINGLE["earlierTwoAndOneMinute"]:  # the same pattern at one and two minutes
            self.assertLessEqual(abs(case["lines"] - case["recommendedLines"]), 1, case["case"])

    def test_the_single_stage_call_recommends_lines_of_the_recorded_length(self) -> None:
        self.assertEqual(math.ceil(SINGLE["target"] / 45), SINGLE["recommendedLines"])  # the recorded request
        count = _recommended_lines(5, SINGLE["target"])
        self.assertEqual(count, math.ceil(SINGLE["target"] / SINGLE_STAGE_LINE_CHARACTERS))
        for job, data in SINGLE["jobs"].items():  # the recorded writing style at the new line count is inside the band
            seconds = draft_playback_seconds(_scene(data["lines"], count), {})
            self.assertTrue(250 <= seconds <= 350, (job, seconds))
        self.assertEqual(_recommended_lines(1, 304), math.ceil(304 / 45))  # one minute (47-character lines) unchanged

    def test_the_single_call_sends_that_count_and_later_calls_keep_theirs(self) -> None:
        request, sent = _request(5), []

        def capture(_request, **kwargs):
            sent.append(kwargs["user"]["sections"][-1]["current_request"]["recommended_new_line_count"])
            raise RuntimeError("captured")

        plan = single_stage_plan(request)
        chapter = {**plan["chapters"][0], "beats": ["D1.1|書き切る"], "final_conclusion": True}
        with patch("server.modules.llm_completion_service.complete_records", side_effect=capture):
            for single_stage in (True, False):
                with self.assertRaises(RuntimeError):
                    generate_draft_dialogue(
                        request, cast_context=[{"cast": "A", "name": "彩"}, {"cast": "B", "name": "葵"}], plan=plan,
                        chapter=chapter, chapter_index=0, requested_characters=SINGLE["target"],
                        remaining_characters=SINGLE["target"], accepted_dialogue={"lines": []}, continuity_state="",
                        token_budget=64_000, cast_alias_by_id=ALIASES, single_stage=single_stage)
        self.assertEqual(sent, [math.ceil(SINGLE["target"] / SINGLE_STAGE_LINE_CHARACTERS), SINGLE["recommendedLines"]])

    def test_the_single_stage_output_is_not_cut_by_the_jobs_planned_tier(self) -> None:
        sent = 8_000  # a single-stage reservation above the job's planned output
        profile = {"provider": "openai", "contextCeiling": 1_000_000, "adaptiveLongForm": True, "outputTokenLimit": 4_000}
        system = "x" * math.ceil((SINGLE["inputTokenEstimate"] - 128) / 1.15 - 2)
        with patch.object(deps.DRAFT_LLM_THREAD_CONTEXT, "capability_profile", dict(profile), create=True):
            self.assertEqual(prepare_draft_llm_call(_request(5), system=system, user={}, max_tokens=sent,
                                                    feature="draft-dialogue"), sent)
        # Before: the tier was chosen for the job's 4,000 tokens, 16,384, and the call kept 16,384 - 9,829 - 1,024.
        self.assertEqual(SINGLE["selectedContext"] - SINGLE["inputTokenEstimate"] - 1024, SINGLE["sentMaxTokens"])


class ThirtyMinuteBatchTests(unittest.TestCase):
    def _profile_batch(self, history: list[dict], maximum: int = 6) -> int:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            path.write_text(json.dumps({deps.draft_yield_profile_key(_request(30)): {
                "schemaVersion": 4, "history": history}}), encoding="utf-8")
            with patch("server.modules.constants.LLM_YIELD_PROFILES_FILE", path):
                return deps.draft_performance_profile(_request(30), maximum)["batch"]

    def test_the_run_reached_six_scenes_per_call(self) -> None:
        self.assertEqual([len(call["sources"]) for call in THIRTY["calls"]], [1, 2, 3, 4, 5])
        self.assertEqual(len(THIRTY["cancelledSixthCall"]["sources"]), 6)

    def test_the_learned_batch_counts_body_calls_only(self) -> None:
        history = THIRTY["profileAtStart"]
        self.assertEqual(self._profile_batch(history), 2)  # was 1: the intros and endings are always alone
        ramp = [{"requestedDevelopments": size, "completedDevelopments": size, "acceptedCharacters": 400 * size,
                 "requestedCharacters": 400 * size, "section": section}
                for size, section in [(1, "intro"), (2, "body"), (3, "body"), (4, "body"), (5, "body"), (6, "body"),
                                      (6, "body"), (1, "body"), (1, "ending")] * 2]
        healthy = [{**item, "requestedDevelopments": 6, "completedDevelopments": 6} if item["section"] == "body"
                   else item for item in ramp]
        self.assertEqual(self._profile_batch(healthy), 6)
        self.assertEqual(self._profile_batch(healthy, 3), 3)  # other routes keep three
        schedule = draft_schedule.planned_call_budget(23, structured=True, learned_batch=2, maximum_batch=6)
        self.assertEqual(schedule["primary"], 12)  # the recorded job planned 23

    def test_the_first_call_writes_one_scene_then_the_learned_batch(self) -> None:
        run = object.__new__(DraftDialogueRun)
        run.batch_size, run.learned_batch, run.maximum_batch, run.calls, run.evidence = 1, 4, 6, 1, []
        run.job_id, run.capability, run.stop_reason = "job", {}, ""
        job = {"usedDialogueBatchSizes": [], "dialogueBatchHistory": [], "dialogueBatchShrinkReasons": [],
               "developmentAcceptance": {}}
        sizes = []
        with patch.dict(deps.DRAFT_JOBS, {"job": job}):
            for call, healthy in enumerate([True, True, True, False, True], start=1):
                run.calls = call
                run.record({"_contract_mode": "schema" if healthy else "legacy"}, ["D1.1"], 0, {}, {"lines": []},
                           [], "", 0, False)
                sizes.append(run.batch_size)
        self.assertEqual(sizes, [4, 5, 6, 1, 2])  # a reset grows by one again


if __name__ == "__main__":
    unittest.main()
