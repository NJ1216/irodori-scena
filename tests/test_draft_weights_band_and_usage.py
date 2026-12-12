"""Replays of two recorded local-model drafts after the scene weights and the ending's share (2026-12-11).

No real LLM calls are made; every number comes from the debug records.

ai_job_902a6e7c4086 (Gemma 4 26B-A4B on llama.cpp, 30 minutes): the plan's 12 weighted scenes became 23 developments,
and every climax was asked for 400 characters against 398 for a normal scene. It used 31 dialogue calls (24 before
the weights): 7 continuations after streams the app stopped on a 「……。」 loop, and one for D1.2, whose end marker
"::D1.2_END|D1.2|" was not read. Its 10 stopped calls sent no usage, so the job's token total became "estimated".

ai_job_dcb83b2b0aae (gemma4 12b on Ollama, 5 minutes): the middle was asked for 975 characters by the rule (the
ending's 400 reserved) and wrote 1,359; the ending kept its 400 (owner decision) and the script ran 380 s.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import math
import unittest
from pathlib import Path
from uuid import uuid4

import server.app  # noqa: F401
from server.modules import draft_packet_budget
from server.modules.draft_dialogue_job import DraftDialogueRun
from server.modules.draft_scoped_protocol import parse_scoped_dialogue
from server.modules.llm_session_usage import begin_llm_operation, finish_llm_operation, record_llm_call, session_usage
from server.registry import deps

FIXTURES = Path(__file__).parent / "fixtures"
LONG = json.loads((FIXTURES / "draft-26b-30min-weights-and-stops.json").read_text(encoding="utf-8"))
SHORT = json.loads((FIXTURES / "draft-12b-5min-band.json").read_text(encoding="utf-8"))
SPEAKERS = {"allowed_speakers": {"A", "B"}, "speaker_aliases": {"A": "A", "B": "B"}, "expression_control": "tags"}
# ai_job_902a6e7c4086 dialogue-02.txt: its opening marker, first and last rows, and its end marker, verbatim.
RECORDED_END_MARKER = (
    "::D1.2|D1.2||\n"
    "B|……。私も、その感覚は分かります。……いえ、貴方が感じているものとは、また少し違って……。"
    "||tags=wistful@line_start|rate=1.00|gap=1.50|direction=遠くを見つめて\n"
    "A|……ええ。……さあ、冷めないうちに。……ゆっくり、お話ししましょう。"
    "||tags=gentle@line_start|rate=1.05|gap=0.50|direction=茶を勧めるように\n"
    "::D1.2_END|D1.2|")
# ai_job_902a6e7c4086 dialogue-14.txt (a stream stopped on a loop), verbatim.
RECORDED_GLUED_ROWS = ("::SOURCE|D3.2\nB|……見てください。この、エネルギーの周期的な変動……。……理論上の予測値を、大幅に上回って"
                       "います。……まるで、何者かが、呼びかけているかのように……。A|……。……。……。……。……これは……。")


def _chapters(record) -> list[dict]:
    return [{"beats": [f"場面{index}" for index in range(len(weights))], "beat_weights": weights} if weights
            else {"objective": "章の目的"} for weights in record["chapterWeights"]]


def _shares(record, **capacity) -> dict[str, int]:
    return {beat.source: beat.target_characters for beat in deps.planned_draft_beats(
        _chapters(record), record["target"], short_framing=True, **capacity)}


def _run(planned: dict[str, int], minutes: float, max_block: int) -> DraftDialogueRun:
    run = object.__new__(DraftDialogueRun)
    order = list(planned)
    run.request = deps.DraftRequest(character_ids=["a", "b"], target_minutes=minutes, theme="再会")
    run.target, run.max_block, run.batch_size = sum(planned.values()), max_block, 1
    run.planned_targets, run.ending_source, run.ending_pending = planned, order[-1], True
    run.accepted, run.source_characters, run.drafted = 0, {}, [{"dialogue": {"lines": []}}]
    run.coverage_queue, run.recovery_queue, run.attempt_counts = order[:-1], [], {}
    run.completed, run.finalized_incomplete = [], set()
    run.developments = [[f"{source}|展開" for source in order]]
    run.pending = [list(run.developments[0])]
    return run


def _accept(run: DraftDialogueRun, source: str, lines) -> None:
    for characters, rate, gap in lines:
        run.drafted[0]["dialogue"]["lines"].append(
            {"text": "あ" * characters, "integrated_direction": {"rate": rate, "gap": gap}})
        run.source_characters[source] = run.source_characters.get(source, 0) + characters
        run.accepted += characters


class SceneWeightTests(unittest.TestCase):
    CLIMAX, LIGHT = ("D3.2", "D4.2", "D6.2"), "D5.2"

    def test_the_recorded_plan_capped_every_scene_at_the_learned_capacity(self) -> None:
        recorded = {sources[0]: requested for _, sources, requested, *_ in reversed(LONG["calls"])}
        old = _shares(LONG, source_capacity=400)
        for source in (*self.CLIMAX, self.LIGHT, "D2.1"):
            self.assertEqual(old[source], recorded[source])
        self.assertEqual([old[source] for source in self.CLIMAX], [400, 400, 400])
        self.assertEqual(old["D2.1"], 398)  # a normal scene: a climax got two characters more

    def test_a_climax_gets_its_weight_within_one_call_and_the_developments_stay(self) -> None:
        old = _shares(LONG, source_capacity=400)
        # D8.2 was asked for 600 characters in one call, so this job's call capacity is 600 or more.
        new = _shares(LONG, source_capacity=400, call_capacity=600)
        self.assertEqual(list(new), list(old))  # the same 23 developments: no extra call
        self.assertEqual(sum(new.values()), LONG["target"])
        normal = new["D2.1"]
        for source in self.CLIMAX:
            self.assertAlmostEqual(new[source] / normal, 1.5, delta=0.01)
        self.assertAlmostEqual(new[self.LIGHT] / normal, 0.6, delta=0.01)
        self.assertEqual((new["D1.1"], new["D8.2"]), (old["D1.1"], old["D8.2"]))  # opening and ending unchanged


class EndMarkerAndContinuationTests(unittest.TestCase):
    def test_an_end_marker_with_a_closing_bar_completes_the_development(self) -> None:
        lines = parse_scoped_dialogue(RECORDED_END_MARKER, owned_source="D1.2", **SPEAKERS)["lines"]
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(line.get("source_complete") for line in lines))

    def test_a_stopped_scene_holding_its_request_is_not_continued(self) -> None:
        run = _run(_shares(LONG, source_capacity=400), 30, 900)
        for source, written in (("D2.1", 262), ("D3.1", 498)):  # both stopped on a loop, requested 398
            run.attempt_counts[source] = 1
            _accept(run, source, [(written, "1.00", "1.0")])
            run._resolve_attempt([source], set(), useful=True, requested={source: 398})
        self.assertEqual(run.recovery_queue, ["D2.1"])
        self.assertIn("D3.1", run.finalized_incomplete)

    def test_the_recorded_outcomes_take_two_calls_fewer(self) -> None:
        attempts: dict[str, list[tuple[int, bool]]] = {}
        for _, sources, _, accepted, completed, _ in LONG["calls"]:
            attempts.setdefault(sources[0], []).append((accepted, sources[0] in completed))
        attempts["D1.2"][0] = (attempts["D1.2"][0][0], True)  # its end marker is now read
        run = _run(_shares(LONG, source_capacity=400, call_capacity=600), 30, 900)
        calls = 0
        while run.coverage_queue or run.recovery_queue or run.ending_pending:
            _, sources, _, targets = run.select()
            source, calls = sources[0], calls + 1
            run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
            outcomes = attempts.get(source, [])
            written, completed = outcomes[min(len(outcomes), run.attempt_counts[source]) - 1] if outcomes else (0, False)
            _accept(run, source, [(written, "1.00", "1.0")] if written else [])
            if completed:
                run.completed.append(source)
            run._resolve_attempt(sources, {source} if completed else set(), useful=bool(written), requested=targets)
        self.assertEqual(len(LONG["calls"]), 31)
        self.assertEqual(calls, 29)


class UsageAccountingTests(unittest.TestCase):
    def _replay(self) -> dict:
        operation_id = f"draft_job_{uuid4().hex}"
        begin_llm_operation(operation_id, "AI台本生成", "openai", "gemma-4-26B-A4B")
        for estimate, usage, output_bytes in LONG["usage"]:
            record_llm_call(operation_id=operation_id, usage=usage, input_estimate=estimate, output_text="あ" * (output_bytes // 3))
        finish_llm_operation(operation_id, "completed")
        return next(item for item in session_usage()["history"] if item["id"] == operation_id)

    def test_the_recorded_total_was_half_estimates(self) -> None:
        reported = sum(usage["totalTokens"] for _, usage, _ in LONG["usage"] if usage)
        estimated = sum(estimate + math.ceil(size / 4) for estimate, usage, size in LONG["usage"] if not usage)
        self.assertEqual((reported, reported + estimated), (176_218, 356_258))
        self.assertEqual(sum(1 for _, usage, _ in LONG["usage"] if not usage), 10)

    def test_stopped_calls_are_scaled_to_the_reported_prompts_and_the_job_is_partial(self) -> None:
        operation = self._replay()
        self.assertEqual(operation["classification"], "partial")  # 22 of 32 calls were reported
        self.assertEqual(operation["usage"]["reportedCalls"], 22)
        self.assertTrue(operation["usage"]["inputEstimated"])  # still marked as containing an estimate
        reported = [(usage["promptTokens"], estimate) for estimate, usage, _ in LONG["usage"] if usage]
        stopped_input = operation["usage"]["inputTokens"] - sum(prompt for prompt, _ in reported)
        raw = sum(estimate for estimate, usage, _ in LONG["usage"] if not usage)
        self.assertLess(stopped_input, raw * 0.5)  # the app's estimate is 2.1-2.4 times the reported prompts
        self.assertGreater(stopped_input, raw * 0.4)
        self.assertLess(operation["usage"]["totalTokens"], 270_000)

    def test_only_estimated_calls_stay_estimated(self) -> None:
        operation_id = f"draft_job_{uuid4().hex}"
        begin_llm_operation(operation_id, "AI台本生成")
        record_llm_call(operation_id=operation_id, usage=None, input_estimate=100, output_text="あいう")
        operation = next(item for item in session_usage()["history"] if item["id"] == operation_id)
        self.assertEqual((operation["classification"], operation["usage"]["inputTokens"]), ("estimated", 100))


class BandTests(unittest.TestCase):
    """The middle already gives up characters for the ending; the ending keeps its planned share (owner decision)."""

    def test_the_recorded_middle_request_followed_the_rule_and_the_ending_keeps_its_share(self) -> None:
        planned = _shares(SHORT, source_capacity=400)
        self.assertEqual(planned, {"D1.1": 160, "D1.2": 480, "D2.1": 480, "D2.2": 400})
        run = _run(planned, 5, 6000)
        by_source: dict[str, list] = {}
        for source, characters, rate, gap in SHORT["lines"]:
            by_source.setdefault(source, []).append((characters, rate, gap))
        requests = []
        for batch in (1, 2, 1):
            run.batch_size = batch
            _, sources, requested, _ = run.select()
            if batch == 2:
                # 975 = the characters to 60 s/min at the measured pace, minus the opening and the ending's 400.
                center = draft_packet_budget.remaining_character_target(
                    run.drafted, run.request, run.accepted, run.target) - run.accepted - planned["D2.2"]
                self.assertEqual(requested, center)
            requests.append(requested)
            if sources == ["D2.2"]:
                break
            for source in sources:
                run.attempt_counts[source] = 1
                _accept(run, source, by_source[source])
            run._resolve_attempt(sources, set(sources), useful=True)
        self.assertEqual(requests, [call[2] for call in SHORT["calls"]])  # 160, 975, 400 as recorded
        # The overrun came from the middle writing 1,359 characters for 975; the ending is not shrunk for it.
        self.assertEqual(SHORT["calls"][1][3], 1359)


class GluedRowTests(unittest.TestCase):
    def test_a_row_glued_to_the_next_speaker_is_split_without_changing_the_text(self) -> None:
        lines = parse_scoped_dialogue(RECORDED_GLUED_ROWS, owned_source="D3.2", **SPEAKERS)["lines"]
        self.assertEqual([(line["character_id"], line["text"]) for line in lines], [
            ("B", "……見てください。この、エネルギーの周期的な変動……。……理論上の予測値を、大幅に上回っています。"
                  "……まるで、何者かが、呼びかけているかのように……。"),
            ("A", "……。……。……。……。……これは……。"),
        ])

    def test_fields_and_unknown_letters_are_not_split(self) -> None:
        raw = "A|今日はね。C|と書いた札。||direction=静かに。B|ではない|rate=1.00"
        lines = parse_scoped_dialogue(raw, owned_source="D1.1", **SPEAKERS)["lines"]
        self.assertEqual([(line["character_id"], line["text"]) for line in lines], [("A", "今日はね。C|と書いた札。")])

    def test_a_single_bar_field_is_not_split(self) -> None:
        raw = "A|今日はね。|direction=静かに。B|ではない"
        lines = parse_scoped_dialogue(raw, owned_source="D1.1", **SPEAKERS)["lines"]
        self.assertEqual([(line["character_id"], line["text"]) for line in lines], [("A", "今日はね。")])
        self.assertTrue(lines[0]["integrated_direction"]["direction"].startswith("静かに。"))

    def test_fields_follow_the_last_glued_row(self) -> None:
        raw = "B|そうですね。A|ええ。||tags=gentle@line_start|rate=1.05"
        lines = parse_scoped_dialogue(raw, owned_source="D1.1", **SPEAKERS)["lines"]
        self.assertEqual([(line["character_id"], line["text"]) for line in lines], [("B", "そうですね。"), ("A", "ええ。")])
        self.assertNotIn("integrated_direction", lines[0])
        self.assertEqual(lines[1]["integrated_direction"]["rate"], "1.05")


if __name__ == "__main__":
    unittest.main()
