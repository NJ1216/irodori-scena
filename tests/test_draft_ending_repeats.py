"""Repeats of a short line in the ending (owner decisions A, 2026-12-11, and B, 2026-12-12).

Replayed from the built-in oMLX Gemma 4 26B-A4B record ai_job_5e3ce5b2db0a (60 minutes, context 32,768, 21:10-21:25
JST; no LLM call). The ending D8.5 (share 600 characters) took dialogue-52 to dialogue-56, and every response closed
with the pair 「共に、光の先へと。」「共に、未来へ。」. Both are under the duplicate filter's 12 characters, so each was
accepted five times and the script ended on the pair alternating. RECORDED holds the lines each call had after the
duplicate filter, as recorded in forward-pipeline.json (acceptedDialogue, split by the calls' acceptedLines).

Decision B is replayed from the same model's record ai_job_76d38ebe0a2a (60 minutes, context 32,768, 2026-12-11 23:45
to 12-12 00:08 JST; no LLM call). The ending D8.5 (share 900 characters) dropped its first third repeat in dialogue-58,
then dialogue-59 to 61 (two copy refunds and both attempts) wrote only variants of the same closing lines and the job
ended ending_incomplete. RECORDED_58 holds dialogue-58's lines after the duplicate filter (16 of its 24 dropped),
re-parsed from dialogue-58.txt; the record kept 7 of them (95 characters) and dropped one under decision A.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import draft_scene_settlement as settlement
from server.modules.draft_dialogue_job import DraftDialogueRun
from server.modules.draft_forward_job import draft_completion_reason
from server.registry import deps
from test_draft_late_copies_and_ending import _run

LIGHT, FUTURE = "共に、光の先へと。", "共に、未来へ。"
RECORDED = {
    52: ["……。……。……。これですべて、ですね。", LIGHT, FUTURE],
    53: ["……。ふふ、まるで、最初からこうなることが決まっていたかのように。",
         "左様でございますね。……私たちは、この瞬間のために、幾千の時を越えて巡り合った。",
         "ええ。……科学が解き明かす真実も、運命が紡ぐ物語も、今はただ……。",
         "……。ただ、貴方の傍にあることこそが、真実なのですね。",
         "……！　……ふふ。そうですね。私たちは、これからも……。", LIGHT, FUTURE,
         "……。さあ、行きましょう。新しい時代の、その先へ。", "はい。……行きましょう。"],
    54: ["……。終わりが来たのですね。私たちの、一つの物語が。",
         "ええ。……。ですが、これは終わりではなく、私たちが選んだ新しい始まりなのです。",
         "ふふ。そうですね。……。あの日、あなたが目覚めた時から、この時を待っていたのかもしれません。",
         "左様でございますね。……。貴方の導きがあったからこそ、私は再び、この世界の色を知ることができました。",
         "……。……。……。さあ、行きましょう。光の先にある、未知なる明日へ。",
         "はい。……行きましょう。共に、光の先へ。", FUTURE, LIGHT],
    55: [FUTURE, LIGHT],
    56: ["……。これですべて、ですね。", "ええ。……。共に、光の先へと。", FUTURE, LIGHT],
}
DAWN, DAWN_NOW = "はい。……新しい夜明けへ。", "ええ。……さあ、新しい夜明けへ。"
RECORDED_58 = [DAWN, "ああ。……行こう。", DAWN, DAWN_NOW, "……。さあ、新しい夜明けへ。", DAWN_NOW, DAWN,
               "はい。……清々しい光ですね。"]
# dialogue-58 as parsed from dialogue-58.txt (speaker, text), and the six earlier accepted lines (D8.4 and before) the
# duplicate filter matched; together they give the recorded 16 duplicates and RECORDED_58.
ROWS_58 = [
    ("B", "さあ、行こう。新しい一日が、我らを待っている。"),
    ("A", "はい。……新しい夜明けへ。"),
    ("B", "ああ。……行こう。"),
    ("A", "はい。……新しい夜明けへ。"),
    ("B", "さあ、行こう。新しい一日が、我らを待っている。"),
    ("A", "ええ。……さあ、新しい夜明けへ。"),
    ("A", "……。さあ、新しい夜明けへ。"),
    ("A", "ええ。……さあ、新しい夜明けへ。"),
    ("A", "はい。……新しい夜明けへ。"),
    ("A", "はい。……清々しい光ですね。"),
    ("A", "ええ。……さあ、新しい夜明けへ。"),
    ("A", "……。さあ、新しい夜明けへ。"),
    ("A", "ええ。……さあ、新しい夜明けへ。"),
    ("A", "はい。……新しい夜明けへ。"),
    ("A", "はい。……清々しい光ですね。"),
    ("A", "はい。……ええ。……さあ、新しい夜明けへ。"),
    ("B", "君と共に歩むこの道が、新しい世界の礎となるだろう。"),
    ("A", "ふふ。……その礎に、私たちの歩みが刻まれてゆくのですね。"),
    ("B", "ああ。……未知なる理の先へ。我々の旅は、まだ始まったばかりだ。"),
    ("A", "はい。……清々しい光の中に、共に踏み出しましょう。"),
    ("B", "ああ。……行こう。"),
    ("A", "はい。……新しい夜明けへ。"),
    ("B", "さあ、行こう。新しい一日が、我らを待っている。"),
    ("A", "ええ。……さあ、新しい夜明けへ。"),
]
PRIOR_58 = [
    "さあ、行こう。新しい一日が、我らを待っている。",
    "はい。……ええ。……さあ、新しい夜明けへ。",
    "君と共に歩むこの道が、新しい世界の礎となるだろう。",
    "ふふ。……その礎に、私たちの歩みが刻まれてゆくのですね。",
    "ああ。……未知なる理の先へ。我々の旅は、まだ始まったばかりだ。",
    "はい。……清々しい光の中に、共に踏み出しましょう。",
]


def _ending_run(order: list[str] | None = None):
    order = order or ["D8.4", "D8.5"]
    run = _run(order, {source: 600 for source in order})
    run.drafted = [{"dialogue": {"lines": []}}]
    return run


def _accept(run, call: int, texts: list[str], source: str = "D8.5") -> tuple[dict, int]:
    """The new step of DraftDialogueRun.step, then the kept lines stored as accepted."""
    run.calls = call
    candidate = {"lines": [{"development_id": source, "text": text} for text in texts]}
    dropped = settlement.drop_ending_repeats(run, candidate)
    run.drafted[0]["dialogue"]["lines"].extend(candidate["lines"])
    return candidate, dropped


def _step(run, call: int, texts: list[str], *, discarded: int = 0, source: str = "D8.5",
          target: int = 600) -> tuple[dict, set[str]]:
    """DraftDialogueRun.step from the duplicate filter on: the repeat drop, settling (the model's own `complete` not
    reported), the ending's refunds, attempts and storing the kept lines."""
    run.calls = call
    run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
    candidate = {"lines": [{"development_id": source, "text": text} for text in texts]}
    discarded += settlement.drop_ending_repeats(run, candidate)
    raw = {"lines": [{"development_id": source}], "_finish_reason": "stop"}
    settlement.settle_by_repeat(run, candidate, raw, "")
    completed = run._settle([source], set(), raw, candidate, {source: target}, discarded)
    run._refund_ending_copies([source], candidate, discarded, "")
    run.finalized_incomplete.update({source} - completed if run.attempt_counts[source] >= 2 else set())
    run.completed.extend([source] if source in completed and source not in run.completed else [])
    run.drafted[0]["dialogue"]["lines"].extend(candidate["lines"])
    run.source_characters[source] = run.source_characters.get(source, 0) + sum(
        len(line["text"]) for line in candidate["lines"])
    run.prior_texts = run.__dict__.get("prior_texts", []) + [line["text"] for line in candidate["lines"]]
    run._resolve_attempt([source], completed, useful=bool(candidate["lines"] or discarded), requested={source: target})
    return candidate, completed


def _ending_texts(run) -> list[str]:
    return [line["text"] for line in run.drafted[0]["dialogue"]["lines"] if line["development_id"] == run.ending_source]


class EndingRepeatTests(unittest.TestCase):
    def test_the_recorded_ending_keeps_each_closing_line_twice(self) -> None:
        run = _ending_run()
        dropped = {call: _accept(run, call, texts)[1] for call, texts in RECORDED.items()}
        self.assertEqual(dropped, {52: 0, 53: 0, 54: 2, 55: 2, 56: 2})
        texts = _ending_texts(run)
        self.assertEqual((texts.count(LIGHT), texts.count(FUTURE)), (2, 2))  # recorded: 5 and 5
        self.assertEqual(run.ending_repeat_drops[:2], [{"call": 54, "source": "D8.5", "text": FUTURE},
                                                    {"call": 54, "source": "D8.5", "text": LIGHT}])
        self.assertEqual(texts[-2:], ["……。これですべて、ですね。", "ええ。……。共に、光の先へと。"])
        # The dropped lines are not part of the ending's share: 542 recorded characters, 494 kept.
        self.assertEqual(sum(len(text) for text in texts), 542 - 3 * (len(LIGHT) + len(FUTURE)))

    def test_the_first_recorded_ending_is_finished_by_its_first_third_repeat(self) -> None:
        run = _ending_run()
        for call in (52, 53):  # no repeat dropped: the 70% rule continues the short ending as before
            _step(run, call, RECORDED[call])
            self.assertTrue(run.ending_pending)
            self.assertNotIn("D8.5", run.completed)
        self.assertEqual(run.ending_fresh["refunds"], 2)
        self.assertNotIn("ending_settled_by_repeat", run.__dict__)
        candidate, completed = _step(run, 54, RECORDED[54])
        self.assertIn("D8.5", completed)  # recorded: dialogue-55 and dialogue-56 followed
        self.assertEqual((run.completed[-1], run.ending_pending), ("D8.5", False))
        self.assertEqual(run.ending_settled_by_repeat, {"call": 54, "dropped": 2})
        self.assertEqual([line["text"] for line in candidate["lines"]], RECORDED[54][:6])

    def test_an_all_dropped_response_finishes_the_ending_with_its_earlier_lines(self) -> None:
        run = _ending_run()
        _step(run, 1, [FUTURE, LIGHT, FUTURE, LIGHT])
        run.publish, run.failed_calls, run.stop_reason = (lambda: None), 0, ""
        candidate, completed = _step(run, 2, [FUTURE, LIGHT], discarded=3)
        self.assertEqual((candidate["lines"], run.ending_settled_by_repeat), ([], {"call": 2, "dropped": 2}))
        self.assertEqual((run.ending_copy_refunds, run.attempt_counts["D8.5"]), (0, 1))  # no copy refund either
        run._reject(["D8.5"], completed, 5, "")
        self.assertEqual(run.stop_reason, "")  # the job finishes normally, not draft_no_usable_output
        self.assertEqual((run.ending_pending, run.finalized_incomplete), (False, set()))

    def test_width_and_whitespace_variants_are_the_same_line(self) -> None:
        run = _ending_run()
        _accept(run, 1, [FUTURE, " 共に、未来へ｡ "])
        self.assertEqual(_accept(run, 2, ["共に、未来へ。　"])[1], 1)
        self.assertEqual(_accept(run, 3, ["共に、未来へ！"])[1], 0)  # different punctuation is another line

    def test_near_empty_lines_are_dropped_only_on_the_third_time_in_the_ending(self) -> None:
        run = _ending_run()
        _, dropped = _accept(run, 1, ["……。", "はい。", "……。", "……。", "はい。"])
        self.assertEqual(dropped, 1)
        self.assertEqual(_ending_texts(run), ["……。", "はい。", "……。", "はい。"])

    def test_other_chapters_lines_are_not_counted(self) -> None:
        run = _ending_run(["D7.4", "D8.5"])
        run.developments = [["D7.4|x"], ["D8.5|x"]]  # D7.4 is in another chapter (decision C counts only the last)
        _, dropped = _accept(run, 1, [FUTURE] * 4, source="D7.4")
        self.assertEqual(dropped, 0)  # an earlier chapter keeps every line
        _, dropped = _accept(run, 2, [FUTURE] * 3)
        self.assertEqual(dropped, 1)  # the D7.4 lines do not count toward the ending's two
        self.assertEqual(run.ending_repeat_drops, [{"call": 2, "source": "D8.5", "text": FUTURE}])


class EndingSettledByRepeatTests(unittest.TestCase):
    """Owner decision B: an ending that shows a third repeat is finished; endings without one keep the 70% rule."""

    def test_the_recorded_ending_is_finished_after_dialogue_58(self) -> None:
        run = _ending_run()
        run.planned_targets["D8.5"] = 900
        candidate, completed = _step(run, 58, RECORDED_58, discarded=16, target=900)
        kept = [line["text"] for line in candidate["lines"]]
        self.assertEqual(kept, RECORDED_58[:6] + RECORDED_58[7:])  # the third 「はい。……新しい夜明けへ。」 is dropped
        self.assertEqual(sum(len(text) for text in kept), 95)  # the recorded accepted characters, of a 900 share
        self.assertIn("D8.5", completed)
        self.assertFalse(run.ending_pending)  # recorded: dialogue-59 to 61 followed, then ending_incomplete
        self.assertEqual(run.ending_settled_by_repeat, {"call": 58, "dropped": 1})
        self.assertEqual((run.attempt_counts["D8.5"], run.ending_copy_refunds), (1, 0))
        self.assertNotIn("ending_fresh", run.__dict__)  # no short-ending refund, no call cap growth
        self.assertEqual(run.ending_repeat_drops, [{"call": 58, "source": "D8.5", "text": DAWN}])
        ending_completed = "D8.5" in run.completed
        self.assertEqual(draft_completion_reason(story_completed=ending_completed and not run.finalized_incomplete,
                                                 duration_ok=True, ending_completed=ending_completed,
                                                 ending_attempted=True), "story_completed")

    def test_an_ending_without_a_dropped_repeat_keeps_the_share_rule(self) -> None:
        run = _ending_run()
        run.call_limit, run.reserve_limit = 10, 2
        _step(run, 9, RECORDED[53])  # nine new lines, 271 of 600 characters, the closing pair twice at most
        self.assertTrue(run.ending_pending)
        self.assertNotIn("D8.5", run.completed)
        self.assertEqual((run.ending_fresh["refunds"], run.attempt_counts["D8.5"], run.call_limit), (1, 0, 11))
        self.assertNotIn("ending_settled_by_repeat", run.__dict__)

    def test_a_middle_scene_repeat_does_not_finish_the_ending(self) -> None:
        run = _ending_run()
        candidate, completed = _step(run, 1, [FUTURE] * 4, source="D8.4", target=600)
        self.assertEqual((len(candidate["lines"]), run.ending_repeats_now), (4, 0))  # one chapter: decision A only
        self.assertNotIn("D8.5", completed)
        self.assertTrue(run.ending_pending)
        self.assertFalse(settlement.settled_by_repeat_now(run))
        _step(run, 2, ["……。終わりが来たのですね。"])  # the ending's next call has no repeat: not settled
        self.assertNotIn("ending_settled_by_repeat", run.__dict__)

    def test_an_ending_written_with_another_scene_is_finished_by_its_repeat_too(self) -> None:
        run = _ending_run()
        _step(run, 1, [FUTURE, FUTURE])
        run.calls = 2
        candidate = {"lines": [{"development_id": "D8.4", "text": "……。"},
                               {"development_id": "D8.5", "text": FUTURE}]}
        self.assertEqual(settlement.drop_ending_repeats(run, candidate), 1)
        self.assertTrue(settlement.settle_by_repeat(run, candidate, {"_finish_reason": "stop"}, ""))
        completed = settlement.settle_ending_call(run, ["D8.4", "D8.5"], {"D8.4"}, candidate["lines"], piece=0,
                                                  dominated=False)
        self.assertEqual(completed, {"D8.4", "D8.5"})


def _job_run() -> DraftDialogueRun:
    """A DraftDialogueRun at its ending call, as step() needs it (select and generate are stubbed per test)."""
    run = DraftDialogueRun.__new__(DraftDialogueRun)
    run.job_id, run.request, run.plan, run.capability = "job-ending-b", None, {}, {}
    run.developments = run.pending = [["D8.4|x", "D8.5|結末"]]
    run.planned_targets, run.source_chapters = {"D8.4": 600, "D8.5": 900}, {"D8.4": 0, "D8.5": 0}
    run.ending_source, run.ending_pending, run.queue_kind = "D8.5", True, "ending"
    run.coverage_queue, run.recovery_queue, run.completed, run.finalized_incomplete = [], [], ["D8.4"], set()
    run.calls, run.accepted, run.failed_calls, run.target, run.max_block = 57, 0, 0, 18240, 1200
    run.used_coverage = run.used_recovery = run.used_ending = run.used_primary = run.used_reserve = 0
    run.primary_limit, run.reserve_limit, run.call_limit, run.ending_limit = 100, 10, 110, 2
    run.attempted, run.processed, run.attempt_counts = set(), set(), {}
    run.source_characters, run.planned_shares, run.inferred_complete, run.reopened = {}, {}, {}, set()
    run.capped_calls = run.ending_copy_refunds = run.copy_continuations = 0
    run.copy_notice = run.sent_notice = run.partial_continuation = False
    run.stop_reason, run.evidence, run.prior_texts = "", [], list(PRIOR_58)
    run.aliases, run.name_to_id = {"A": "A", "B": "B"}, {}
    run.batch_size = run.learned_batch = run.maximum_batch = 1
    run.drafted = [{"index": 0, "chapter": {}, "dialogue": {"lines": []}, "spoken": 0, "discarded_duplicates": 0,
                    "target": 0}]
    run.select = lambda: (["D8.5|結末"], ["D8.5"], 900, {"D8.5": 900})
    return run


class EndingStepTests(unittest.TestCase):
    """Owner decision B through DraftDialogueRun.step, with the recorded response as the stubbed generate."""

    def setUp(self) -> None:
        deps.DRAFT_JOBS["job-ending-b"] = {"usedDialogueBatchSizes": [], "dialogueBatchHistory": [],
                                           "dialogueBatchShrinkReasons": [], "developmentAcceptance": {}}
        self.addCleanup(deps.DRAFT_JOBS.pop, "job-ending-b", None)
        for name in ("draft_job_state.update_draft_job", "draft_job_state.advance_draft_progress",
                     "workspace.record_draft_yield"):
            patcher = patch(f"server.modules.{name}")
            patcher.start()
            self.addCleanup(patcher.stop)

    def _step(self, rows, *, failure: str = "", **raw) -> DraftDialogueRun:
        run = _job_run()
        lines = [{"character_id": speaker, "text": text, "development_id": "D8.5"} for speaker, text in rows]
        run.generate = lambda *_args: ({"lines": lines, "_finish_reason": "stop", **raw}, failure)
        self.more = run.step()
        return run

    def test_the_recorded_dialogue_58_finishes_the_ending(self) -> None:
        run = self._step(ROWS_58)
        self.assertEqual((run.evidence[-1]["acceptedLines"], run.evidence[-1]["discardedLines"]), (7, 17))
        self.assertEqual(run.source_characters["D8.5"], 95)
        self.assertIn("D8.5", run.completed)  # recorded: dialogue-59 to 61 followed, then ending_incomplete
        self.assertFalse(self.more)
        self.assertEqual((run.ending_pending, run.ending_copy_refunds, run.attempt_counts["D8.5"]), (False, 0, 1))
        self.assertEqual(run.completion_reasons(), "")
        written = {}
        with patch("server.modules.workspace.write_draft_debug_response", side_effect=lambda _path, text: written.update(
                json.loads(text))):
            run.debug_directory = Path("/nonexistent")  # the writer is patched: nothing is written
            run.request = type("Request", (), {"target_minutes": 60})()
            run.write_diagnostics()
        self.assertEqual(written["endingSettledByRepeat"], {"call": 58, "dropped": 1})

    def test_a_context_sized_piece_that_settles_gets_no_refund_or_cap_growth(self) -> None:
        run = self._step(ROWS_58, _requested_characters=400, _context_capped=True)
        self.assertIn("D8.5", run.completed)
        self.assertEqual((run.__dict__.get("piece_refunds", {}), run.call_limit, run.reserve_limit), ({}, 110, 10))
        self.assertEqual(run.attempt_counts["D8.5"], 1)

    def test_a_response_that_leaves_the_ending_without_lines_is_not_settled(self) -> None:
        run = self._step([("A", "……。")] * 3)  # the third is dropped, the two kept are not semantic content
        self.assertEqual((run.ending_repeats_now, run.drafted[0]["dialogue"]["lines"]), (1, []))
        self.assertNotIn("D8.5", run.completed)
        self.assertNotIn("ending_settled_by_repeat", run.__dict__)
        self.assertTrue(self.more)  # decision A's path: an all-copies response does not use up an attempt
        self.assertEqual((run.ending_pending, run.attempt_counts["D8.5"], run.ending_copy_refunds), (True, 0, 1))

    def test_a_call_cut_by_the_output_limit_does_not_finish_the_ending(self) -> None:
        for raw, failure in (({"_finish_reason": "length"}, ""), ({}, "stream interrupted: ReadTimeout")):
            run = self._step(ROWS_58, failure=failure, **raw)
            self.assertEqual(run.ending_repeats_now, 1)
            self.assertNotIn("D8.5", run.completed)
            self.assertNotIn("ending_settled_by_repeat", run.__dict__)
            self.assertTrue(run.ending_pending)


if __name__ == "__main__":
    unittest.main()
