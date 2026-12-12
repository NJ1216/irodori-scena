"""Which scenes count as finished, replayed from recorded runs (2026-12-11).

Gemma 4 26B-A4B 4-bit on the built-in oMLX: the 30-minute ai_job_2aca2b8c9db1 ended with 10 of 16 scenes complete
and the 60-minute ai_job_3b8b35164bb1 with 36 of 46, both `scenes_incomplete` although their endings completed. The
open scenes were left `complete: false` by the model although it went on to the next scene of the same response
(D3.1 of the 30-minute call 8; D1.4, D1.5, D2.2, D2.5, D3.3, D5.2 of the 60-minute run) or already held their planned
share (D4.2: 781 characters of 653). In the 60-minute run, later calls were mostly copies of earlier lines, which the
duplicate filter rightly dropped, while the model still reported the scene (and the ending D8.5: 189 of 600
characters, 10 of 17 lines dropped) complete. The fixture keeps each recorded call's scenes, reported completion,
finish reason, requested shares, the scenes present in the raw response, and the accepted characters per scene
(matched against the accepted dialogue); it holds no dialogue text.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path

import server.app  # noqa: F401
from server.modules.draft_dialogue_job import DraftDialogueRun

RECORD = json.loads((Path(__file__).parent / "fixtures" / "draft-26b-scene-settlement.json").read_text(encoding="utf-8"))


def _order(record) -> list[str]:
    sources = {source for call in record["calls"] for source in call["sources"]}
    return sorted(sources, key=lambda source: tuple(int(part) for part in source[1:].split(".")))


def _run(record, order=None) -> DraftDialogueRun:
    run = object.__new__(DraftDialogueRun)
    order = order or _order(record)
    run.planned_targets, run.ending_source, run.ending_pending = {source: 0 for source in order}, order[-1], True
    run.source_characters, run.attempt_counts, run.completed = {}, {}, []
    run.finalized_incomplete, run.planned_shares, run.inferred_complete, run.reopened = set(), {}, {}, set()
    run.coverage_queue, run.recovery_queue = [], []
    run.developments = [[f"{source}|x" for source in order]]
    return run


def _candidate(call) -> dict:
    lines = [{"development_id": source, "text": "あ" * characters} for source, characters in call["new"].items()]
    lines += [{"development_id": call["sources"][0], "text": ""}] * max(0, call["kept"] - len(lines))
    return {"lines": lines}


def replay(record, capped_calls=(), order=None):
    """Apply each recorded call's outcome with the current settlement rules; (run, continued scenes per call)."""
    run, continued = _run(record, order), {}
    for call in record["calls"]:
        sources = call["sources"]
        for source in sources:
            run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
        raw = {"lines": [{"development_id": source} for source in call["rawSources"]], "_finish_reason": call["finish"]}
        candidate = _candidate(call)
        piece = sum(call["targets"].values()) if call["call"] in capped_calls else 0
        completed = run._settle(sources, set(call["reported"]), raw, candidate, call["targets"], call["discarded"], piece)
        run.finalized_incomplete.update(
            {source for source in sources if run.attempt_counts.get(source, 0) >= 2} - completed)
        run.completed.extend(source for source in sources if source in completed and source not in run.completed)
        run.recovery_queue.clear()
        if not call["kept"]:
            copies = bool(call["discarded"])
            if not copies:
                run.finalized_incomplete.update(source for source in sources if source not in completed)
            run._resolve_attempt(sources, completed, useful=copies)
        else:
            for source, characters in call["new"].items():
                run.source_characters[source] = run.source_characters.get(source, 0) + characters
            run._resolve_attempt(sources, completed, useful=True, requested=call["targets"])
        continued[call["call"]] = list(run.recovery_queue) + (
            [run.ending_source] if run.ending_source in sources and run.ending_pending else [])
    return run, continued


def finished(run) -> set[str]:
    return set(run.completed) - (run.finalized_incomplete - set(run.completed))


class RecordedSceneSettlementTests(unittest.TestCase):
    def test_the_recorded_runs_left_scenes_open(self) -> None:
        self.assertEqual(len(RECORD["30min"]["completed"]), 10)
        self.assertEqual(len(RECORD["60min"]["completed"]), 36)

    def test_a_scene_the_response_went_past_counts_as_finished(self) -> None:
        run, _ = replay(RECORD["30min"])
        self.assertEqual(run.inferred_complete["D3.1"], "moved_on")
        run, _ = replay(RECORD["60min"])
        for source in ("D1.4", "D1.5", "D2.2", "D2.5", "D3.3", "D5.2"):
            self.assertEqual(run.inferred_complete[source], "moved_on", source)

    def test_a_scene_holding_its_share_counts_as_finished(self) -> None:
        run, continued = replay(RECORD["30min"])
        self.assertEqual(run.inferred_complete["D4.2"], "share_written")  # 781 of 653
        self.assertEqual(run.inferred_complete["D1.1"], "share_written")  # 271 + 162 of 320, after its continuation
        self.assertEqual(continued[1], ["D1.1"])  # 271 of 320 after the first call: continued once, as before

    def test_a_copied_response_does_not_finish_its_scene(self) -> None:
        run, continued = replay(RECORD["60min"])
        call = next(call for call in RECORD["60min"]["calls"] if call["call"] == 34)
        self.assertEqual((call["sources"], call["reported"], call["new"], call["discarded"]),
                         (["D7.1"], ["D7.1"], {"D7.1": 106}, 15))
        self.assertIn("D7.1", run.reopened)
        self.assertEqual(continued[34], ["D7.1"])
        # The ending: 189 of 600 characters, 10 of 17 lines dropped as copies; it gets its second attempt.
        self.assertIn("D8.5", run.reopened)
        self.assertEqual(continued[44], ["D8.5"])

    def test_an_all_copies_response_continues_its_scene_once(self) -> None:
        _, continued = replay(RECORD["60min"])
        call = next(call for call in RECORD["60min"]["calls"] if call["call"] == 24)
        self.assertEqual((call["sources"], call["kept"], call["discarded"]), (["D5.4"], 0, 10))
        self.assertEqual(continued[24], ["D5.4"])

    def test_the_recorded_runs_count_more_finished_scenes(self) -> None:
        run, _ = replay(RECORD["30min"])
        # 10 recorded; D6.2 and D7.1 stay open (two attempts, under share). The ending D8.2 (370 of 600 characters,
        # under ENDING_COMPLETE_RATIO) is now continued, a call this replay cannot write, so 13 of the 14 others count.
        self.assertEqual(len(finished(run)), 13)
        self.assertTrue(run.ending_pending)
        self.assertEqual(sorted(run.finalized_incomplete - set(run.completed)), ["D6.2", "D7.1"])
        # The 60-minute replay cannot write the continuations that now follow the copied responses: it shows that
        # nine open scenes count as finished, ten copied ones no longer do, and 14 calls queue a continuation.
        run, continued = replay(RECORD["60min"])
        self.assertEqual(len(run.inferred_complete), 9)
        self.assertEqual(len(run.reopened), 10)
        self.assertEqual(sum(bool(value) for value in continued.values()), 14)

    def test_a_context_sized_piece_does_not_use_up_an_attempt(self) -> None:
        record = {"calls": [
            {"call": 1, "sources": ["D1.1"], "reported": ["D1.1"], "finish": "stop", "targets": {"D1.1": 400},
             "rawSources": ["D1.1"], "new": {"D1.1": 150}, "kept": 4, "discarded": 0},
            {"call": 2, "sources": ["D1.1"], "reported": [], "finish": "stop", "targets": {"D1.1": 250},
             "rawSources": ["D1.1"], "new": {"D1.1": 150}, "kept": 4, "discarded": 0},
            {"call": 3, "sources": ["D1.1"], "reported": ["D1.1"], "finish": "stop", "targets": {"D1.1": 100},
             "rawSources": ["D1.1"], "new": {"D1.1": 120}, "kept": 3, "discarded": 0},
            {"call": 4, "sources": ["D1.2"], "reported": ["D1.2"], "finish": "stop", "targets": {"D1.2": 400},
             "rawSources": ["D1.2"], "new": {"D1.2": 400}, "kept": 10, "discarded": 0}]}
        run, continued = replay(record, capped_calls={1, 2, 3})
        # A claimed completion of a 150-character piece of a 400-character scene continues it, three pieces long.
        self.assertEqual((continued[1], continued[2], continued[3]), (["D1.1"], ["D1.1"], []))
        self.assertEqual(finished(run), {"D1.1", "D1.2"})
        self.assertEqual(run.source_characters["D1.1"], 420)


def _pieces(source, count, *, written, target, reported=(), finish="length", start=2):
    return [{"call": start + index, "sources": [source], "reported": list(reported), "finish": finish,
             "targets": {source: target}, "rawSources": [source], "new": {source: written}, "kept": 3,
             "discarded": 0} for index in range(count)]


def _calls_until_settled(record, capped):
    """The calls made until the scene written in pieces (the second call's) is no longer continued."""
    source = record["calls"][1]["sources"][0]
    ending = _order(record)[-1]
    for count in range(2, len(record["calls"]) + 1):
        run, _ = replay({"calls": record["calls"][:count]}, capped_calls=capped, order=_order(record))
        if source not in run.recovery_queue and not (source == ending and run.ending_pending):
            return count, run
    return len(record["calls"]), run


class ContextPieceBoundTests(unittest.TestCase):
    """Review repro (endloop.py): context-sized ending pieces that never say `complete` must still end."""

    OPENING = {"call": 1, "sources": ["D1.1"], "reported": ["D1.1"], "finish": "stop", "targets": {"D1.1": 400},
               "rawSources": ["D1.1"], "new": {"D1.1": 400}, "kept": 10, "discarded": 0}

    def test_an_ending_written_in_pieces_settles_once_it_holds_its_share(self) -> None:
        record = {"calls": [self.OPENING, *_pieces("D1.2", 10, written=200, target=300)]}
        calls, run = _calls_until_settled(record, set(range(2, 12)))
        self.assertEqual(calls, 3)  # 200 + 200 characters of a 300-character ending, then it is finished
        self.assertIn("D1.2", run.completed)
        self.assertFalse(run.ending_pending)

    def test_pieces_that_never_reach_the_share_stop_after_the_refund_limit(self) -> None:
        record = {"calls": [self.OPENING, *_pieces("D1.2", 20, written=10, target=300)]}
        calls, run = _calls_until_settled(record, set(range(2, 22)))
        # ceil(300 / 300) + 2 refunded pieces, then the ending's two counted attempts.
        self.assertEqual(calls, 1 + 3 + 2)
        self.assertFalse(run.ending_pending)

    def test_a_middle_scene_in_pieces_is_bounded_too(self) -> None:
        middle = _pieces("D1.2", 20, written=10, target=200)
        ending = {**self.OPENING, "call": 22, "sources": ["D1.3"], "targets": {"D1.3": 400},
                  "rawSources": ["D1.3"], "new": {"D1.3": 400}}
        calls, run = _calls_until_settled({"calls": [self.OPENING, *middle, ending]}, set(range(2, 22)))
        self.assertEqual(calls, 1 + 3 + 2)  # refunded pieces, then two counted attempts
        self.assertIn("D1.2", run.finalized_incomplete)

    def test_a_piece_complete_counts_from_seventy_percent_of_the_share(self) -> None:
        def settled(written):
            record = {"calls": [self.OPENING, *_pieces("D1.2", 1, written=written, target=400, reported=["D1.2"],
                                                       finish="stop"),
                                {**self.OPENING, "call": 3, "sources": ["D1.3"], "targets": {"D1.3": 400},
                                 "rawSources": ["D1.3"], "new": {"D1.3": 400}}]}
            run, _ = replay(record, capped_calls={2})
            return "D1.2" in run.completed
        self.assertFalse(settled(270))
        self.assertTrue(settled(280))


if __name__ == "__main__":
    unittest.main()
