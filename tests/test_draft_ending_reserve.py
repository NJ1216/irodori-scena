"""The ending keeps its planned share, replayed from recorded schedules (2026-12-11).

ai_job_abc3990d8fe6 (Gemma 4 26B-A4B on llama.cpp, 30 minutes, 23 scenes): the middle scenes wrote 1.2-5 times their
request, the script reached the band's center before the ending, and the ending D8.2 was asked for 80 characters
instead of its planned 600. Its one answer row, "::D8.2|B|台詞…||::SOURCE_END|", was then not read at all.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path

import server.app  # noqa: F401
from server.modules import draft_packet_budget
from server.modules.draft_dialogue_job import DraftDialogueRun
from server.modules.draft_forward_job import draft_completion_reason
from server.registry import deps
from test_draft_gemma26b_recorded import legacy_lines

FIXTURES = Path(__file__).parent / "fixtures"
RECORD = json.loads((FIXTURES / "draft-26b-30min-ending-schedule.json").read_text(encoding="utf-8"))
# ai_job_abc3990d8fe6 dialogue-23.txt, verbatim.
RECORDED_INLINE_ENDING = ("::D8.2|B|……あら、そんなに真剣な顔をして。……ふふ、これでもう、迷うことはないわ。……さあ、行きましょう。"
                          "私たちの物語の、真の幕開けを刻むために。@line_start, bright|rate=1.10|gap=0.80"
                          "|direction=明るく、未来を見据えて||::SOURCE_END|")


def _run(minutes: float = 30) -> DraftDialogueRun:
    chapters = [{"beats": ["x"] * count} for count in RECORD["chapters"]]
    planned = {beat.source: beat.target_characters for beat in deps.planned_draft_beats(
        chapters, RECORD["target"], source_capacity=900, short_framing=True)}
    run = object.__new__(DraftDialogueRun)
    order = list(planned)
    run.request = deps.DraftRequest(character_ids=["a", "b"], target_minutes=minutes, theme="再会")
    run.target, run.max_block, run.batch_size = RECORD["target"], 900, 1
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


def _replay(run: DraftDialogueRun, written) -> list[tuple[str, int]]:
    """Select every call with the new shares; `written(source, requested)` gives the accepted lines."""
    requests = []
    while run.coverage_queue or run.recovery_queue or run.ending_pending:
        _, sources, requested, _ = run.select()
        requests.append((sources[0], requested))
        for source in sources:
            run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
            _accept(run, source, written(source, requested))
        run._resolve_attempt(sources, set(sources), useful=True)
    return requests


class RecordedEndingShareTests(unittest.TestCase):
    def test_the_recorded_ending_was_asked_for_the_floor(self) -> None:
        self.assertEqual(RECORD["calls"][-1]["sources"], ["D8.2"])
        self.assertEqual(RECORD["calls"][-1]["requested"], 80)
        self.assertEqual(_run().planned_targets["D8.2"], 600)

    def test_the_recorded_overrun_leaves_the_ending_its_planned_share(self) -> None:
        by_source: dict[str, list] = {}
        for source, characters, rate, gap in RECORD["lines"]:
            by_source.setdefault(source, []).append((characters, rate, gap))
        run = _run()
        requests = _replay(run, lambda source, _: by_source.get(source, []))
        self.assertEqual([source for source, _ in requests], [call["sources"][0] for call in RECORD["calls"]])
        self.assertEqual(requests[-1], ("D8.2", 600))
        # The band's headroom absorbed the overrun, so no middle scene was cut below its planned share.
        self.assertTrue(all(requested >= run.planned_targets[source] for source, requested in requests[1:-1]))
        before_ending = draft_packet_budget.accepted_duration(run.drafted, run.request)
        ending_seconds = 600 * before_ending / run.accepted
        self.assertLessEqual(before_ending + ending_seconds, 30 * 70)

    def test_a_two_times_overrun_shrinks_the_middle_and_never_the_ending(self) -> None:
        run = _run()
        requests = _replay(run, lambda _, requested: [(45, "1.00", None)] * round(2 * requested / 45))
        self.assertEqual(requests[-1], ("D8.2", run.planned_targets["D8.2"]))
        middle = [requested for _, requested in requests[1:-1]]
        self.assertLess(min(middle), max(middle))  # later middle scenes gave up characters, the ending did not
        self.assertEqual(len(requests), len(run.planned_targets))  # no extra call


class CompletionReasonTests(unittest.TestCase):
    def test_a_written_ending_with_an_unfinished_middle_scene_is_not_an_unfinished_ending(self) -> None:
        # ai_job_6f77992a84eb (gemma4 12b, 5 min): D2.2 (the ending) completed, D1.2 and D2.1 were left unfinished.
        self.assertEqual(draft_completion_reason(story_completed=False, duration_ok=True, ending_completed=True,
                                                 ending_attempted=True), "scenes_incomplete")
        self.assertEqual(draft_completion_reason(story_completed=False, duration_ok=True, ending_completed=False,
                                                 ending_attempted=True), "ending_incomplete")
        self.assertEqual(draft_completion_reason(story_completed=False, duration_ok=True, ending_completed=False,
                                                 ending_attempted=False), "ending_not_attempted")
        self.assertEqual(draft_completion_reason(story_completed=True, duration_ok=False, ending_completed=True,
                                                 ending_attempted=True), "story_completed_short")


class InlineSourceMarkerTests(unittest.TestCase):
    def test_a_row_with_its_markers_inline_is_read_and_completes_the_ending(self) -> None:
        lines = legacy_lines(RECORDED_INLINE_ENDING)
        self.assertEqual(len(lines), 1)
        # The "@line_start, bright" tail (no "|" before the tags) is a separate, known leak of this model's rows.
        self.assertTrue(lines[0]["text"].startswith(
            "……あら、そんなに真剣な顔をして。……ふふ、これでもう、迷うことはないわ。……さあ、行きましょう。"
            "私たちの物語の、真の幕開けを刻むために。"))
        self.assertEqual(lines[0]["integrated_direction"]["direction"], "明るく、未来を見据えて")
        self.assertTrue(all(line.get("source_complete") for line in lines))
        self.assertTrue(all(line.get("development_id") == "D8.2" for line in lines))

    def test_markers_on_their_own_rows_are_unchanged(self) -> None:
        raw = "::SOURCE|D1.1\nA|こんにちは。||rate=1.00\n::SOURCE_END|D1.1"
        lines = legacy_lines(raw)
        self.assertEqual([line["text"] for line in lines], ["こんにちは。"])
        self.assertTrue(lines[0].get("source_complete"))


if __name__ == "__main__":
    unittest.main()
