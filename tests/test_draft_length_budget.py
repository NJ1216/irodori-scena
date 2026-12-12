"""The draft's character target, its per-call share and the exchange-loop stop, from recorded runs (2026-12-11)."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import draft_packet_budget
from server.modules.draft_call_fit import fit_dialogue_request, output_reservation
from server.modules.draft_dialogue import _loop_text
from server.modules.draft_dialogue_job import DraftDialogueRun
from server.modules.export_estimates import draft_playback_seconds
from server.modules.draft_single_stage import SINGLE_STAGE_MAXIMUM_RATIO
from server.modules.partial_json import extract_source_lines
from server.registry import deps

FIXTURES = Path(__file__).parent / "fixtures"


def _request(minutes: float, **overrides) -> deps.DraftRequest:
    return deps.DraftRequest(character_ids=["a", "b"], target_minutes=minutes, theme="再会", **overrides)


def _drafted(lines) -> list[dict]:
    rows = [{"text": "あ" * length, "integrated_direction": {
        **({"rate": rate} if rate is not None else {}), **({"gap": gap} if gap is not None else {})}}
        for length, rate, gap in lines]
    return [{"dialogue": {"lines": rows}}]


def _completion_seconds(lines, gap: float) -> float:
    """What the completion check measures on the saved lines (rate 1.2 is the project default)."""
    scenes = [{"lines": [{"text": "あ" * length, "speechRate": rate, "gapSeconds": line_gap}
                         for length, rate, line_gap in lines]}]
    return draft_playback_seconds(scenes, {"speechRate": 1.2, "lineGap": gap})


def _first_characters(lines, target: int):
    kept, total = [], 0
    for line in lines:
        if total >= target:
            break
        kept.append(line)
        total += line[0]
    return kept


class TargetCharactersTests(unittest.TestCase):
    def test_default_targets_aim_at_sixty_seconds_per_minute_with_the_lines_own_rate(self) -> None:
        self.assertEqual(draft_packet_budget.duration_character_target(_request(5)), 1520)
        self.assertEqual(draft_packet_budget.duration_character_target(_request(30)), 9120)

    def test_the_project_speech_rate_is_not_the_line_rate(self) -> None:
        # The dialogue prompt never sees the project rate; each line is read at its own rate.
        self.assertEqual(draft_packet_budget.duration_character_target(_request(5, speech_rate=1.6)), 1520)
        slow = _request(5, performance_speech_rate_min=0.6, performance_speech_rate_max=0.8)
        self.assertEqual(draft_packet_budget.expected_line_rate(slow), 0.8)
        self.assertLess(draft_packet_budget.duration_character_target(slow), 1520)

    def test_the_recorded_run_meets_the_band_at_the_new_target_and_overshot_at_the_old_one(self) -> None:
        record = json.loads((FIXTURES / "draft-length-sonnet-5min.json").read_text(encoding="utf-8"))
        self.assertEqual(record["target"], 1872)  # the old target, which this run reached
        self.assertGreater(_completion_seconds(record["lines"], 0.7), 350)
        for gap in (0.7, 2.0):  # most recorded lines carry no gap, so playback adds the project gap to them
            with self.subTest(gap=gap):
                target = draft_packet_budget.duration_character_target(_request(5, line_gap=gap))
                seconds = _completion_seconds(_first_characters(record["lines"], target), gap)
                self.assertTrue(250 <= seconds <= 350, (target, seconds))

    def test_a_gapless_run_is_measured_with_the_project_gap_everywhere(self) -> None:
        # The re-measure during the run and the completion check both add the project gap to a line without one.
        request = _request(5, line_gap=2.0)
        lines = [[40, "1.00", None]] * 10
        self.assertEqual(draft_packet_budget.accepted_duration(_drafted(lines), request),
                         _completion_seconds(lines, 2.0))
        self.assertAlmostEqual(_completion_seconds(lines, 2.0), 10 * 40 / 5.5 + 9 * 2.0, delta=0.1)

    def test_the_capability_profile_plans_for_the_same_target(self) -> None:
        request = _request(30, provider="openai", base_url="https://api.anthropic.com", model="claude-sonnet-5-5")
        with patch("server.modules.draft_capability.openai_profile", return_value={}) as profile:
            deps.build_draft_capability_profile(request, [], adaptive_long_form=False)
            deps.build_draft_capability_profile(request, [], adaptive_long_form=True)
        planned = [call.args[1].target_characters for call in profile.call_args_list]
        self.assertEqual(planned, [9120, deps.draft_generation_target(9120)])


class SingleStageHeadroomTests(unittest.TestCase):
    @staticmethod
    def _fit(**options):
        user = {"sections": [{"current_packet": [{"beats": ["D1.1|x"]}]},
                             {"accepted_dialogue_and_current_request": {"recommended_new_line_count": 14}}]}
        profile = {"providerOutputTokenLimit": 64000}
        with patch("server.modules.draft_capability.active_draft_capability_profile", return_value=profile):
            result = fit_dialogue_request(None, "s", user, 608, 2400, **options)
        return result, user["sections"][1]["accepted_dialogue_and_current_request"]

    def test_the_single_call_may_write_up_to_the_band_upper_bound(self) -> None:
        # A 2-minute single-stage call cannot be re-measured and continued after its ending, so a fast-reading result
        # needs room inside the one call: up to 70 of the target's 60 s per minute, with that output reserved.
        (_sources, requested, tokens), targets = self._fit(extra_output_tokens=500,
                                                           maximum_ratio=SINGLE_STAGE_MAXIMUM_RATIO)
        self.assertEqual(requested, 608)
        self.assertEqual(targets["maximum_new_spoken_characters"], 710)
        self.assertEqual(tokens, output_reservation(710, 608 / 14) + 500)

    def test_packet_calls_keep_their_five_percent_maximum(self) -> None:
        (_sources, requested, tokens), targets = self._fit()
        self.assertEqual(targets["maximum_new_spoken_characters"], 639)
        self.assertEqual(tokens, output_reservation(608, 608 / 14))


class SourceShareTests(unittest.TestCase):
    def _run(self, sources: list[str], target: int) -> SimpleNamespace:
        share = target // len(sources)
        return SimpleNamespace(
            planned_targets={source: share for source in sources}, source_characters={}, accepted=0,
            coverage_queue=sources[:-1], recovery_queue=[], ending_pending=True, ending_source=sources[-1],
            drafted=[{"dialogue": {"lines": []}}], request=_request(30), target=target, max_block=6000)

    def test_the_first_scene_gets_its_planned_share_not_the_whole_script(self) -> None:
        # Recorded: a 29-scene 30-minute job asked its first scene for all 11,231 characters.
        sources = [f"D{index // 4 + 1}.{index % 4 + 1}" for index in range(29)]
        run = self._run(sources, 11231)
        shares = DraftDialogueRun.source_shares(run, ["D1.1"])
        self.assertLessEqual(shares["D1.1"], 11231 // 29 + 1)

    def test_a_batch_shares_with_the_remaining_scenes_and_the_ending(self) -> None:
        sources = ["D1.1", "D1.2", "D1.3", "D2.1", "D2.2"]
        run = self._run(sources, 1520)
        run.coverage_queue = ["D1.2", "D1.3", "D2.1"]
        run.source_characters, run.accepted = {"D1.1": 300}, 300
        shares = DraftDialogueRun.source_shares(run, ["D1.2", "D1.3"])
        self.assertEqual(sorted(shares), ["D1.2", "D1.3"])
        self.assertLess(sum(shares.values()), 1520 - 300)

    def test_a_single_stage_draft_still_writes_its_only_scene_in_full(self) -> None:
        run = self._run(["D1.1"], 608)
        self.assertEqual(DraftDialogueRun.source_shares(run, ["D1.1"]), {"D1.1": 608})


class ExchangeLoopTests(unittest.TestCase):
    def test_the_recorded_two_line_exchange_loop_is_detected_in_the_stream(self) -> None:
        content = (FIXTURES / "v5-draft-dialogue-exchange-loop.txt").read_text(encoding="utf-8")
        rows, _ = extract_source_lines(content, ["D2.4"])
        projected = "\n".join(f"{row['speaker']}|{row['text']}" for row in rows)
        # The extractor keeps repetitions (it once merged them and hid the loop), so both readings see it.
        self.assertIn("2発話", deps.draft_dialogue_loop_reason(projected))
        self.assertIn("2発話", deps.draft_dialogue_loop_reason(_loop_text(content, ["D2.4"])))

    def test_a_reply_that_echoes_a_line_a_few_times_is_not_a_loop(self) -> None:
        texts = ["A|はい。", "B|本当に？", "A|はい。", "B|本当に？", "A|ええ、本当です。"] + [
            f"{'AB'[index % 2]}|台詞{index}" for index in range(12)]
        self.assertIsNone(deps.draft_dialogue_loop_reason("\n".join(texts)))

    def _stream(self, deliveries):
        """Stream the recorded loop through the Ollama record path, token by token, counting loop reads."""
        content = (FIXTURES / "v5-draft-dialogue-exchange-loop.txt").read_text(encoding="utf-8")
        reads = []
        contract = replace(self._contract(), loop_source=lambda text: reads.append(len(text)) or _loop_text(text, ["D2.4"]))

        def native(_request, *, on_progress=None, **_kwargs):
            for end in deliveries(len(content)):
                on_progress(content[:end])
            return content, None

        request = deps.DraftRequest(base_url="http://127.0.0.1:11434/v1", model="m", provider="ollama",
                                    character_ids=["cast-a"], target_minutes=1, theme="続ける。")
        with tempfile.TemporaryDirectory() as directory, \
                patch("server.modules.ollama_native.ollama_native_completion", native), \
                self.assertRaises(deps.DraftStreamLoopError):
            deps.complete_records(request, contract=contract, system="s", user={}, max_tokens=4096, stream=True,
                                  loop_detector=deps.draft_dialogue_loop_reason,
                                  debug_response_path=Path(directory) / "dialogue.txt")
        return content, reads

    def test_the_loop_check_is_throttled_per_token_and_still_stops_the_loop(self) -> None:
        content, reads = self._stream(lambda size: range(1, size + 1))  # one character per token
        self.assertLess(len(reads), len(content) // 200)
        self.assertLess(reads[-1], len(content))  # stopped before the end of the stream

    def test_the_tail_after_the_last_throttled_check_is_checked_at_the_end(self) -> None:
        _content, reads = self._stream(lambda size: [200])  # the stream ends before a throttled check is due
        self.assertEqual(len(reads), 1)

    def _contract(self):
        request = deps.DraftRequest(base_url="http://127.0.0.1:9999/v1", model="m", character_ids=["cast-a"],
                                    target_minutes=1, theme="続ける。", expression_control="tags")
        response = deps.LlmContractResult(records=(), mode="schema", raw_response="", manifest=(),
                                          transport=deps.LlmTransportResult(content="", partial=True))
        capabilities = {"structuredOutput": {"streaming": {"state": "schema_validated"}}}
        with patch("server.modules.llm_completion_service.complete_records", return_value=response) as completion, \
                patch("server.modules.llm_registry_metadata.resolve_llm_capabilities", return_value=capabilities):
            deps.generate_draft_dialogue(
                request, cast_context=[{"cast": "A", "name": "莉里"}], plan={"story_bible": "", "chapters": []},
                chapter={"title": "章", "beats": ["D2.4|導入"]}, chapter_index=0, requested_characters=320,
                remaining_characters=320, accepted_dialogue={"lines": []}, continuity_state="",
                completion_ledger={"completed_sources": [], "completed_chapters": [], "confirmed_closing_states": []},
                token_budget=6144, cast_alias_by_id={"cast-a": "A"})
        return completion.call_args.kwargs["contract"]

    def test_the_dialogue_contract_reads_the_loop_from_the_raw_stream(self) -> None:
        contract = self._contract()
        content = (FIXTURES / "v5-draft-dialogue-exchange-loop.txt").read_text(encoding="utf-8")
        self.assertIsNotNone(deps.draft_dialogue_loop_reason(contract.loop_source(content)))


class RecordedLongLocalDraftTests(unittest.TestCase):
    """gemma4 12b (Ollama), 30 minutes, 24 scenes (job d6b1f83ebd9c, 2026-12-11): the scheduler went back to
    continue D1.1 after D8.2 and gave the ending the whole shortfall."""

    def setUp(self) -> None:
        self.record = json.loads((FIXTURES / "draft-12b-30min-schedule.json").read_text(encoding="utf-8"))
        chapters = [{"beats": ["a", "b", "c"]} for _ in range(8)]
        self.planned = {beat.source: beat.target_characters for beat in deps.planned_draft_beats(
            chapters, self.record["target"], source_capacity=900, short_framing=True)}

    def _run(self, *, written: set[str]) -> DraftDialogueRun:
        run = object.__new__(DraftDialogueRun)
        order = list(self.planned)
        lines = [line for line in self.record["lines"] if line[0] in written]
        run.request, run.target, run.max_block, run.batch_size = _request(30), self.record["target"], 6000, 1
        run.planned_targets, run.ending_source, run.ending_pending = self.planned, order[-1], True
        run.drafted = _drafted([line[1:] for line in lines])
        run.accepted = sum(line[1] for line in lines)
        run.source_characters = {}
        for line in lines:
            run.source_characters[line[0]] = run.source_characters.get(line[0], 0) + line[1]
        run.coverage_queue = [source for source in order[:-1] if source not in written]
        run.recovery_queue, run.attempt_counts, run.completed, run.finalized_incomplete = [], {}, [], set()
        run.developments = [[f"{source}|展開" for source in order]]
        run.pending = [list(run.developments[0])]
        return run

    def test_the_record_continued_the_opening_scene_after_the_last_body_scene(self) -> None:
        written, behind, order = set(), None, list(self.planned)
        for call in self.record["calls"]:
            if behind is None and any(order.index(source) > order.index(call["sources"][0]) for source in written):
                behind = (call["call"], call["sources"][0])
            written.update(call["sources"] if call["accepted"] else [])
        self.assertEqual(behind, (23, "D1.1"))

    def test_a_scene_continues_right_after_its_attempt_and_never_behind_a_later_one(self) -> None:
        # Replay each scene's recorded attempts in the new order: (accepted characters, completed) per attempt.
        attempts: dict[str, list[tuple[int, bool]]] = {}
        for call in self.record["calls"]:
            for source in call["sources"]:
                attempts.setdefault(source, []).append(
                    (call["accepted"] // len(call["sources"]), source in call["completed"]))
        run, order, selected = self._run(written=set()), list(self.planned), []
        while run.coverage_queue or run.recovery_queue or run.ending_pending:
            _, sources, _, _ = run.select()
            later = [item for item in order[order.index(sources[0]) + 1:] if run.source_characters.get(item)]
            self.assertEqual(later, [], sources)
            selected.append(sources[0])
            completed = set()
            for source in sources:
                run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
                accepted, done = (attempts.get(source) or [(0, False)]).pop(0)
                run.source_characters[source] = run.source_characters.get(source, 0) + accepted
                run.accepted += accepted
                completed |= {source} if done else set()
            run._resolve_attempt(sources, completed, useful=True)
        self.assertEqual(selected[:3], ["D1.1", "D1.1", "D1.2"])
        self.assertEqual(selected[-1], "D8.3")

    def _batch_outcome(self, run, written: dict[str, int], completed: set[str]) -> list[str]:
        sources = list(written)
        for source, characters in written.items():
            run.attempt_counts[source] = 1
            run.source_characters[source] = characters
        run.coverage_queue = [source for source in run.coverage_queue if source not in sources]
        run._resolve_attempt(sources, completed, useful=True)
        return run.recovery_queue

    def test_a_skipped_middle_scene_is_written_next_and_a_partial_earlier_one_is_kept(self) -> None:
        # One call wrote D2.1 (unfinished) and D2.3 (unfinished) but skipped D2.2.
        run = self._run(written={"D1.1", "D1.2", "D1.3"})
        queue = self._batch_outcome(run, {"D2.1": 120, "D2.2": 0, "D2.3": 90}, set())
        self.assertEqual(queue, ["D2.2", "D2.3"])
        self.assertIn("D2.1", run.finalized_incomplete)
        self.assertEqual(run.select()[1], ["D2.2"])

    def test_a_skipped_scene_before_the_ending_is_written_before_the_ending(self) -> None:
        run = self._run(written=set(self.planned) - {"D8.2", "D8.3"})
        queue = self._batch_outcome(run, {"D8.1": 0, "D8.2": 200}, {"D8.2"})
        self.assertEqual(queue, ["D8.1"])
        run.accepted = 0  # below the target, so the skipped scene is written before the ending
        self.assertEqual(run.select()[1], ["D8.1"])

    def test_the_ending_is_asked_for_its_planned_share_not_the_shortfall(self) -> None:
        recorded = next(call for call in self.record["calls"] if call["sources"] == ["D8.3"])
        self.assertEqual(recorded["requested"], 4937)
        run = self._run(written=set(self.planned) - {"D8.3"})
        self.assertEqual(run.source_shares(["D8.3"]), {"D8.3": self.planned["D8.3"]})

    def test_a_late_scene_is_raised_at_most_to_the_planned_capacity(self) -> None:
        recorded = next(call for call in self.record["calls"] if call["sources"] == ["D8.2"] and call["call"] > 24)
        self.assertEqual(recorded["requested"], 1523)
        run = self._run(written=set(self.planned) - {"D8.2", "D8.3"})
        self.assertEqual(run.source_shares(["D8.2"]), {"D8.2": 900})



class RecordedAnthropicBatchingTests(unittest.TestCase):
    """Claude Sonnet 5.5, 30 minutes, 23 scenes (job db22de62b85d, 2026-12-11). The job announced 23 primary calls,
    the prediction before a batch size is learned (one scene per call), yet wrote up to three scenes per call."""

    RECORDED = [(["D1.1"], 295), (["D1.2", "D1.3"], 851), *[
        ([f"D{chapter}.{scene}" for scene in (1, 2, 3)], accepted)
        for chapter, accepted in zip(range(2, 8), (1389, 1430, 1377, 1146, 1127, 1180))], (["D8.1"], 282), (["D8.2"], 398)]

    def test_the_forward_only_schedule_keeps_the_recorded_three_scene_calls(self) -> None:
        order = [source for sources, _ in self.RECORDED for source in sources]
        run = object.__new__(DraftDialogueRun)
        run.request, run.target, run.max_block, run.job_id, run.capability = _request(30), 9120, 6000, "job", {}
        run.batch_size, run.maximum_batch, run.calls, run.evidence, run.stop_reason = 1, 3, 0, [], ""
        run.planned_targets = {source: 9120 // len(order) for source in order}
        run.ending_source, run.ending_pending, run.drafted = order[-1], True, _drafted([])
        run.accepted, run.source_characters, run.attempt_counts = 0, {}, {}
        run.coverage_queue, run.recovery_queue, run.completed, run.finalized_incomplete = order[:-1], [], [], set()
        run.developments = [[f"{source}|展開" for source in order]]
        run.pending = [list(run.developments[0])]
        accepted_by_call = {tuple(sources): accepted for sources, accepted in self.RECORDED}
        job = {"usedDialogueBatchSizes": [], "dialogueBatchHistory": [], "dialogueBatchShrinkReasons": [],
               "developmentAcceptance": {}}
        selected = []
        with patch.dict(deps.DRAFT_JOBS, {"job": job}):
            while run.has_work():
                _, sources, _, _ = run.select()
                selected.append(sources)
                run.calls += 1
                for source in sources:  # every recorded call completed all its scenes
                    run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
                    run.source_characters[source] = accepted_by_call[tuple(sources)] // len(sources)
                run.accepted += accepted_by_call[tuple(sources)]
                run.record({"_contract_mode": "schema"}, sources, 0, {}, {"lines": []}, [], "", 0, False)
                run.completed.extend(sources)
                run._resolve_attempt(sources, set(sources), useful=True)
        self.assertEqual(selected, [sources for sources, _ in self.RECORDED])
        self.assertEqual(len(selected), 10)


if __name__ == "__main__":
    unittest.main()
