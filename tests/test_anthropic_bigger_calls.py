"""Bigger Anthropic calls for the paid experiment (docs/notes/ai-draft-pipeline.md, 2026-12-11): five-minute drafts in one
call when the whole output fits the model's known limit, and up to six scenes per dialogue call on that route only.

Recorded baselines (Claude Sonnet 5.5): ai_job_95b1a5d41bc6, 5 minutes, 2 casts, target 1,520 characters, planning call
plus 3 dialogue calls; ai_job_db22de62b85d, 30 minutes, 23 scenes, 10 dialogue calls with at most 3 scenes each."""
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
from server.modules.draft_call_fit import output_reservation
from server.modules.draft_dialogue_job import DraftDialogueRun
from server.modules.draft_single_stage import (
    MEASURED_ROUTE_DIALOGUE_BATCH, SINGLE_STAGE_LINE_CHARACTERS, SINGLE_STAGE_MAXIMUM_RATIO, SINGLE_STAGE_OUTPUT_MARGIN,
    dialogue_batch_limit,
    single_stage_eligible, single_stage_header_tokens, single_stage_output_tokens,
)
from server.registry import deps

LIMIT = 64000
FIVE_MINUTES = 1520  # ai_job_95b1a5d41bc6
OTHER_OFFICIAL = ("https://api.openai.com/v1", "https://generativelanguage.googleapis.com/v1beta/openai")


def _request(minutes: float = 5, base_url: str = "https://api.anthropic.com/v1", control: str = "tags") -> deps.DraftRequest:
    return deps.DraftRequest(base_url=base_url, provider="openai", model="claude-sonnet-5-5", character_ids=["a", "b"],
                             target_minutes=minutes, theme="再会", expression_control=control)


def _eligible(request: deps.DraftRequest, target: int = FIVE_MINUTES, *, limit: int | None = LIMIT,
              casts: int = 2) -> bool:
    return single_stage_eligible(request, target, target, structured=True, provider_output_limit=limit, cast_count=casts)


class FiveMinuteSingleStageTests(unittest.TestCase):
    def test_the_recorded_five_minute_anthropic_draft_is_written_in_one_call(self) -> None:
        self.assertTrue(_eligible(_request(5)))
        self.assertTrue(_eligible(_request(2), 600))  # the earlier threshold still holds

    def test_longer_drafts_and_other_endpoints_keep_the_planning_call(self) -> None:
        self.assertFalse(_eligible(_request(5.5), 1672))
        self.assertFalse(_eligible(_request(10), 3040))
        for base_url in OTHER_OFFICIAL:  # OpenAI and Gemini are unmeasured: unchanged
            self.assertFalse(_eligible(_request(5, base_url)), base_url)
        self.assertFalse(_eligible(_request(5, control="emoji")))
        self.assertFalse(_eligible(_request(5), limit=None))

    def test_the_whole_script_and_its_header_must_fit_the_known_output_limit(self) -> None:
        reserved = math.ceil(FIVE_MINUTES * SINGLE_STAGE_MAXIMUM_RATIO)
        need = output_reservation(reserved, SINGLE_STAGE_LINE_CHARACTERS) + single_stage_header_tokens(2)
        self.assertEqual(single_stage_output_tokens(FIVE_MINUTES, 2, 5), need)
        self.assertLess(need + SINGLE_STAGE_OUTPUT_MARGIN, LIMIT)
        self.assertTrue(_eligible(_request(5), limit=need + SINGLE_STAGE_OUTPUT_MARGIN))
        self.assertFalse(_eligible(_request(5), limit=need + SINGLE_STAGE_OUTPUT_MARGIN - 1))
        self.assertFalse(_eligible(_request(5), limit=need + SINGLE_STAGE_OUTPUT_MARGIN, casts=3))  # more casts, more header


class AnthropicBatchLimitTests(unittest.TestCase):
    def test_only_the_measured_anthropic_route_writes_six_scenes_per_call(self) -> None:
        def limit(request: deps.DraftRequest, *, schema: bool = True, structured: bool = True, output: int | None = LIMIT) -> int:
            return dialogue_batch_limit(request, schema_batching=schema, structured=structured, provider_output_limit=output)

        self.assertEqual(limit(_request(30)), MEASURED_ROUTE_DIALOGUE_BATCH)
        self.assertEqual(MEASURED_ROUTE_DIALOGUE_BATCH, 6)
        for base_url in OTHER_OFFICIAL:
            self.assertEqual(limit(_request(30, base_url)), draft_schedule.STRUCTURED_BATCH, base_url)
        self.assertEqual(limit(_request(30, "http://127.0.0.1:8080/v1")), 3)  # local servers
        self.assertEqual(limit(_request(30, control="emoji")), 3)
        self.assertEqual(limit(_request(30), output=None), 3)
        self.assertEqual(limit(_request(30), schema=False), 1)

    def test_the_schedule_and_the_learned_batch_honour_the_route_limit(self) -> None:
        self.assertEqual(draft_schedule.planned_call_budget(23, structured=True, learned_batch=6)["batch"], 3)
        wide = draft_schedule.planned_call_budget(23, structured=True, learned_batch=6, maximum_batch=6)
        self.assertEqual((wide["batch"], wide["predicted"]), (6, 5))
        narrow = draft_schedule.planned_call_budget(23, structured=True, learned_batch=6)
        self.assertEqual(wide["hardCap"], narrow["hardCap"])  # the safety cap does not depend on the batch
        history = [{"acceptedCharacters": 2400, "requestedCharacters": 2400, "requestedDevelopments": 6,
                    "completedDevelopments": 6} for _ in range(5)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            path.write_text(json.dumps({deps.draft_yield_profile_key(_request(30)): {
                "schemaVersion": 4, "history": history}}), encoding="utf-8")
            with patch("server.modules.constants.LLM_YIELD_PROFILES_FILE", path):
                self.assertEqual(deps.draft_performance_profile(_request(30))["batch"], 3)
                self.assertEqual(deps.draft_performance_profile(_request(30), 6)["batch"], 6)


class RecordedThirtyMinuteReplayTests(unittest.TestCase):
    """The 23 scenes of ai_job_db22de62b85d replayed with every call completing its scenes, as all recorded calls did."""

    ORDER = [f"D{chapter}.{scene}" for chapter in range(1, 8) for scene in (1, 2, 3)] + ["D8.1", "D8.2"]

    def _replay(self, maximum_batch: int) -> tuple[list[list[str]], list[dict[str, int]]]:
        run = object.__new__(DraftDialogueRun)
        run.request, run.target, run.max_block, run.job_id, run.capability = _request(30), 9120, 9120, "job", {}
        run.batch_size, run.maximum_batch, run.calls, run.evidence, run.stop_reason = 1, maximum_batch, 0, [], ""
        run.planned_targets = {source: 9120 // len(self.ORDER) for source in self.ORDER}
        run.ending_source, run.ending_pending = self.ORDER[-1], True
        run.drafted = [{"dialogue": {"lines": []}}]
        run.accepted, run.source_characters, run.attempt_counts = 0, {}, {}
        run.coverage_queue, run.recovery_queue, run.completed, run.finalized_incomplete = self.ORDER[:-1], [], [], set()
        run.developments = [[f"{source}|展開" for source in self.ORDER]]
        run.pending = [list(run.developments[0])]
        job = {"usedDialogueBatchSizes": [], "dialogueBatchHistory": [], "dialogueBatchShrinkReasons": [],
               "developmentAcceptance": {}}
        selected, shares = [], []
        with patch.dict(deps.DRAFT_JOBS, {"job": job}):
            while run.has_work():
                _, sources, _, targets = run.select()
                selected.append(sources)
                shares.append(targets)
                run.calls += 1
                for source in sources:
                    run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
                    run.source_characters[source] = run.planned_targets[source]
                    run.accepted += run.planned_targets[source]
                run.record({"_contract_mode": "schema"}, sources, 0, {}, {"lines": []}, [], "", 0, False)
                run.completed.extend(sources)
                run._resolve_attempt(sources, set(sources), useful=True)
        return selected, shares

    def test_six_scene_calls_write_the_same_scenes_forward_in_fewer_calls(self) -> None:
        three, _ = self._replay(3)
        six, shares = self._replay(6)
        self.assertEqual([len(sources) for sources in three], [1, 2, 3, 3, 3, 3, 3, 3, 1, 1])  # as recorded
        self.assertEqual([len(sources) for sources in six], [1, 2, 3, 4, 5, 6, 1, 1])
        self.assertEqual([source for sources in six for source in sources], self.ORDER)  # forward only, no gaps
        self.assertEqual(six[-1], ["D8.2"])  # the ending keeps its own call
        self.assertEqual(shares[-1], {"D8.2": 9120 // len(self.ORDER)})  # and its planned share
        for targets in shares:
            self.assertLessEqual(max(targets.values()), draft_schedule.MAX_DEVELOPMENT_TARGET)


if __name__ == "__main__":
    unittest.main()
