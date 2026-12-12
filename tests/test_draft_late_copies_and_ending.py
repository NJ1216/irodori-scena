"""Long local drafts: copies late in the job, the ending, and line breaks in the text (2026-12-11).

Replayed from the built-in oMLX Gemma 4 26B-A4B 4-bit records of 2026-12-11 (no LLM call):

- ai_job_1f0566e3280f (60 minutes, context 32,768): 15,189 / 18,240 characters, the ending D8.6 not written. Its 12
  failed calls were no errors: every line of each response repeated accepted lines and was dropped. Both attempts of
  the ending were such copies, and each retry after an all-copies response was sent byte-identical (calls 22-23,
  46-47, 48-49, 59-60). Responses began with the line previous_chapter_state had just repeated as "this scene's
  latest line" (dialogue-59 opened with it). Two texts kept the characters "\\n" (dialogue-09, dialogue-17).
- ai_job_046601523641 (30 minutes, context 8,192): the ending D8.2 (360 characters planned) was written in two
  context-sized pieces of 70 and 48 characters, each closed with its end marker, then stopped as two attempts: the
  job-wide reserve of piece refunds (31) had all gone to the scenes up to D6.3.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app  # noqa: F401
from server.registry import deps
from server.modules.draft_call_fit import fit_dialogue_request
from server.modules.draft_dialogue import normalize_draft_dialogue
from server.modules.draft_dialogue_job import DraftDialogueRun
from server.modules.draft_dialogue_prompt import (
    CHAPTER_LATEST_POINTER, COPY_NOTICE, LATER_CHAPTER_START, dialogue_expression, dialogue_user_message,
)
from server.modules.draft_scoped_protocol import parse_scoped_dialogue
from server.modules.draft_scene_settlement import ENDING_COPY_REFUNDS
from server.modules.draft_schedule import PIECE_CALL_CAP_FACTOR, piece_call_limit
from server.modules.dialogue_text_hygiene import join_text_breaks
from test_llm_prompt_cache import DRAFT_CAST, DRAFT_CHAPTERS, _draft_request

BS = "\\"
# dialogue-09 (tail of its single physical row) and dialogue-17 line 7, as the model wrote them.
RECORDED_09 = (f"NORMAL|B|……ふふ。今の私たちが、新しい歴史の、最初の一歩になるのですね。{BS}nA|……ええ。貴方の導く先へ、私も共に。"
               f"……歩んで参ります。{BS}nB|……ええ。共に、歩んでいきましょう。{BS}n::SOURCE_END|D2.3|")
RECORDED_17 = (f"NORMAL|A|……眩暈、ですか。{BS}{BS}n{BS}{BS}nそれは、何か……予感のようなものが、お二人を揺さぶっているのでしょうか。"
               "||tags=serious@line_end|rate=1.05|gap=0.50|direction=問いかけるように")


def _parse(content: str, source: str) -> list[dict]:
    raw = parse_scoped_dialogue(content, owned_source=source, allowed_speakers={"A", "B"},
                                speaker_aliases={"A": "A", "B": "B"}, expression_control="tags")
    return raw["lines"]


class TextBreakTests(unittest.TestCase):
    def test_the_recorded_texts_kept_the_escaped_breaks(self) -> None:
        self.assertTrue(_parse(RECORDED_09, "D2.3")[-1]["text"].endswith(f"{BS}n"))
        self.assertIn(f"{BS}{BS}n", _parse(RECORDED_17, "D3.4")[0]["text"])

    def test_a_break_inside_the_text_is_joined_and_nothing_else_changes(self) -> None:
        lines = normalize_draft_dialogue({"lines": _parse(RECORDED_09, "D2.3") + _parse(RECORDED_17, "D3.4")},
                                         permitted={"A", "B"}, character_name_to_id={}, chapter_index=1)["lines"]
        self.assertEqual([line["text"] for line in lines], [
            "……ふふ。今の私たちが、新しい歴史の、最初の一歩になるのですね。",
            "……ええ。貴方の導く先へ、私も共に。……歩んで参ります。",
            "……ええ。共に、歩んでいきましょう。",
            "……眩暈、ですか。それは、何か……予感のようなものが、お二人を揺さぶっているのでしょうか。"])
        self.assertTrue(lines[2]["source_complete"])
        self.assertEqual(lines[3]["integrated_direction_source_text"], lines[3]["text"])
        self.assertEqual(lines[3]["integrated_direction"]["direction"], "問いかけるように")

    def test_words_keep_one_space_and_clean_text_stays(self) -> None:
        self.assertEqual(join_text_breaks(f"そうだね{BS}nでも"), "そうだね でも")
        self.assertEqual(join_text_breaks("そうだね\nでも、"), "そうだね でも、")
        self.assertEqual(join_text_breaks("……。ふふ、どうぞ。"), "……。ふふ、どうぞ。")


def _run(order: list[str], shares: dict[str, int]) -> DraftDialogueRun:
    run = object.__new__(DraftDialogueRun)
    run.planned_targets, run.ending_source, run.ending_pending = dict(shares), order[-1], True
    run.source_characters, run.attempt_counts, run.completed = {}, {}, []
    run.finalized_incomplete, run.planned_shares, run.inferred_complete, run.reopened = set(), {}, {}, set()
    run.coverage_queue, run.recovery_queue, run.ending_copy_refunds = [], [], 0
    run.developments = [[f"{source}|x" for source in order]]
    return run


def _ending_call(run, *, new: int, reported: bool, discarded: int, piece: int, target: int) -> None:
    """One ending call applied as DraftDialogueRun.step does (settle, refunds, attempts)."""
    source = run.ending_source
    run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
    lines = [{"development_id": source, "text": "あ" * new}] if new else []
    candidate, targets = {"lines": lines}, {source: target}
    raw = {"lines": [{"development_id": source}], "_finish_reason": "stop"}
    completed = run._settle([source], {source} if reported else set(), raw, candidate, targets, discarded, piece)
    run._refund_ending_copies([source], candidate, discarded, "")
    run.finalized_incomplete.update({source} - completed if run.attempt_counts[source] >= 2 else set())
    run.completed.extend([source] if source in completed and source not in run.completed else [])
    if new:
        run.source_characters[source] = run.source_characters.get(source, 0) + new
    run._resolve_attempt([source], completed, useful=bool(new or discarded), requested=targets)


class EndingTests(unittest.TestCase):
    def test_ending_pieces_are_not_cut_by_the_middle_scenes_refunds(self) -> None:
        run = _run(["D6.3", "D8.2"], {"D6.3": 300, "D8.2": 360})
        run.reserve_limit, run.piece_refunds = 31, {"D6.3": 31}  # all used before the ending
        _ending_call(run, new=70, reported=True, discarded=0, piece=134, target=360)  # call 45
        _ending_call(run, new=48, reported=True, discarded=2, piece=159, target=290)  # call 46
        # Recorded: two attempts, ending_pending false, 118 of 360 characters, ending_incomplete.
        self.assertTrue(run.ending_pending)
        self.assertEqual(run.attempt_counts["D8.2"], 0)
        self.assertNotIn("D8.2", run.completed)
        _ending_call(run, new=150, reported=True, discarded=0, piece=150, target=242)
        self.assertIn("D8.2", run.completed)  # 268 characters, over 70% of 360, closed by the model

    def test_a_middle_scene_still_stops_at_the_job_reserve(self) -> None:
        run = _run(["D7.1", "D8.2"], {"D7.1": 505, "D8.2": 360})
        run.reserve_limit, run.piece_refunds = 31, {"D6.3": 31}
        run.attempt_counts["D7.1"] = 1
        run._settle(["D7.1"], set(), {"lines": [], "_finish_reason": "stop"},
                    {"lines": [{"development_id": "D7.1", "text": "あ" * 168}]}, {"D7.1": 505}, 0, 125)
        self.assertEqual(run.attempt_counts["D7.1"], 1)

    def test_an_all_copies_ending_gets_more_attempts_twice(self) -> None:
        run = _run(["D8.5", "D8.6"], {"D8.5": 900, "D8.6": 900})
        for discarded in (16, 8):  # calls 59 and 60: every line a copy
            _ending_call(run, new=0, reported=False, discarded=discarded, piece=0, target=900)
        self.assertTrue(run.ending_pending)  # recorded: no ending after these two
        self.assertEqual(run.ending_copy_refunds, ENDING_COPY_REFUNDS)
        for _ in range(2):
            _ending_call(run, new=0, reported=False, discarded=8, piece=0, target=900)
        self.assertFalse(run.ending_pending)  # bounded: two ordinary attempts after the two refunds

    def test_a_continuation_does_not_take_the_endings_calls(self) -> None:
        run = _run(["D8.5", "D8.6"], {"D8.5": 900, "D8.6": 900})
        run.calls, run.call_limit, run.ending_limit = 105, 107, 2
        self.assertFalse(run._continuation_allowed())
        run.calls = 104
        self.assertTrue(run._continuation_allowed())


def _user(requested: int, final: bool = True) -> dict:
    return {"sections": [
        {"current_packet": [{"beats": ["D8.2|結末"], "final_conclusion": final, "mandatory_completion": True}]},
        {"current_request": {"minimum_new_spoken_characters": requested, "target_new_spoken_characters": requested,
                             "source_target_characters": {"D8.2": requested},
                             "recommended_new_line_count": -(-requested // 40)}},
    ]}


# ai_job_046601523641's dialogue calls: (call, characters the scene asked for, characters the context fitted, accepted).
CALLS_8K = [[1,320,320,333],[2,418,326,393],[3,422,240,254],[4,152,152,123],[5,417,242,176],[6,232,216,73],[7,155,155,260],[8,408,191,119],[9,281,212,238],[10,400,207,262],[11,138,120,119],[12,401,208,283],[13,407,172,142],[14,264,196,245],[15,414,176,238],[16,168,163,190],[17,249,177,178],[18,419,166,231],[19,177,155,113],[20,422,157,261],[21,147,136,208],[22,421,147,244],[23,165,97,137],[24,427,112,142],[25,276,117,89],[26,182,123,180],[27,431,120,191],[28,229,125,137],[29,674,155,217],[30,433,116,146],[31,269,116,199],[32,464,118,153],[33,289,109,179],[34,489,90,190],[35,261,80,113],[36,122,103,111],[37,505,125,168],[38,300,92,133],[39,577,102,150],[40,379,106,165],[41,718,99,108],[42,562,110,131],[43,900,129,148],[44,900,113,61],[45,360,134,70],[46,290,159,48]]


class ContextSizedCallCapTests(unittest.TestCase):
    """The 8,192 job's cap (54 calls, 31 in reserve) was set before the job; its pieces needed about 70 calls."""

    def replay(self) -> DraftDialogueRun:
        run = object.__new__(DraftDialogueRun)
        run.job_id, run.target, run.accepted, run.ending_limit = "job", 9120, 0, 2
        run.call_limit = run.initial_call_limit = 54
        run.reserve_limit = 31
        with patch("server.modules.draft_job_state.update_draft_job"):
            for call, asked, fitted, accepted in CALLS_8K:
                run.calls, run.accepted = call, run.accepted + accepted
                if fitted < asked:
                    run._scale_call_limit(accepted)
        return run

    def test_the_cap_follows_the_pieces_within_its_bound(self) -> None:
        run = self.replay()
        self.assertEqual(run.accepted, 8049)
        recent = [accepted for _, asked, fitted, accepted in CALLS_8K if fitted < asked][-8:]
        piece = sum(recent) / len(recent)
        # Room for the 1,071 missing characters in pieces of the recent yield, plus the ending's two calls.
        self.assertGreaterEqual(run.call_limit - 46, -(-(9120 - 8049) // piece) + 2)
        self.assertGreater(run.call_limit, 54)
        self.assertLessEqual(run.call_limit, 54 * PIECE_CALL_CAP_FACTOR)
        self.assertEqual(run.reserve_limit - 31, run.call_limit - 54)

    def test_the_bound_stops_a_runaway(self) -> None:
        self.assertEqual(piece_call_limit(54, 54, calls=40, remaining=100000, piece=10, ending=2), 162)
        self.assertEqual(piece_call_limit(60, 54, calls=10, remaining=0, piece=100, ending=2), 60)  # never lowered


class EndingPieceTests(unittest.TestCase):
    def setUp(self) -> None:
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = {"jobContext": 8192}
        self.addCleanup(setattr, deps.DRAFT_LLM_THREAD_CONTEXT, "capability_profile", None)

    def fit(self, input_tokens: int, requested: int = 360) -> tuple[bool, int]:
        user = _user(requested)
        with patch("server.modules.draft_capability.estimate_llm_input_tokens", return_value=input_tokens):
            _, written, _ = fit_dialogue_request(None, "s", user, requested, 4096)
        return user["sections"][0]["current_packet"][0]["final_conclusion"], written

    def test_a_piece_far_short_of_the_ending_does_not_conclude(self) -> None:
        final, written = self.fit(6365)  # call 45's input estimate on the 8,192 context
        self.assertLess(written, 0.7 * 360)
        self.assertFalse(final)
        self.assertTrue(deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile["contextCapped"])

    def test_the_piece_that_covers_the_ending_concludes(self) -> None:
        self.assertEqual(self.fit(3000), (True, 360))
        self.assertFalse(deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile["contextCapped"])  # no call-cap scaling
        self.assertTrue(self.fit(6365, requested=140)[0])


class CopyGuardTests(unittest.TestCase):
    def _generate(self, run) -> dict:
        captured = {}

        def fake(*_args, **kwargs):
            captured.update(kwargs)
            return {"lines": []}, None
        with patch("server.modules.draft_dialogue.generate_draft_dialogue", side_effect=fake), \
                patch("server.modules.draft_job_state.begin_draft_llm_call"), \
                patch("server.modules.draft_stream_progress.draft_stream_progress_reporter"):
            run.generate(["D8.6|結末"], ["D8.6"], 900, {"D8.6": 900}, 1)
        return captured

    def _run(self) -> DraftDialogueRun:
        run = DraftDialogueRun.__new__(DraftDialogueRun)
        run.job_id, run.request, run.cast_context, run.aliases, run.seed = "job", None, [], {}, None
        run.plan, run.chapters = {}, [{"title": "1"}, {"title": "8"}]
        run.developments = run.pending = [[], ["D8.6|結末"]]
        run.source_chapters, run.planned_targets = {"D8.6": 1}, {"D8.6": 900}
        run.attempted, run.completed, run.partial_continuation = set(), [], False
        run.calls, run.accepted, run.target, run.token_budget = 59, 0, 18240, 3290
        run.drafted = [{"dialogue": {"lines": []}}, {"dialogue": {"lines": []}}]
        run.debug_directory = Path("/nonexistent")
        run.copy_notice = run.sent_notice = False
        run.copy_continuations = 0
        return run

    def test_the_call_after_copies_carries_the_notice_once(self) -> None:
        run = self._run()
        self.assertNotIn("copy_notice", self._generate(run))
        run.copy_notice = True  # set by step() after dialogue-59: 16 lines dropped, none kept
        self.assertTrue(self._generate(run)["copy_notice"])
        self.assertNotIn("copy_notice", self._generate(run))
        self.assertEqual(run.copy_continuations, 1)

    def test_previous_chapter_state_no_longer_repeats_the_last_lines(self) -> None:
        run = self._run()
        self.assertEqual(self._generate(run)["continuity_state"], LATER_CHAPTER_START)
        run.drafted[1]["dialogue"]["lines"].append(
            {"character_id": "B", "text": "さあ、準備は整いましたね。いよいよ、私たちの新しい歩みが始まります。"})
        self.assertEqual(self._generate(run)["continuity_state"], CHAPTER_LATEST_POINTER)

    def test_the_notice_is_part_of_the_current_request(self) -> None:
        request = _draft_request("tags")
        expression = dialogue_expression(request, {"cast-a": "A"})
        common = {"cast_context": DRAFT_CAST, "plan": {"story_bible": "x", "chapters": DRAFT_CHAPTERS},
                  "packet_chapters": [], "requested_characters": 300, "remaining_characters": 900,
                  "accepted_dialogue": {"lines": []}, "continuity_state": "", "completion_ledger": None,
                  "cast_alias_by_id": {"cast-a": "A"}, "source_targets": {"D1.1": 300}}
        plain = dialogue_user_message(request, expression, **common)
        noticed = dialogue_user_message(request, expression, copy_notice=True, **common)
        self.assertNotIn("repeat_notice", json.dumps(plain, ensure_ascii=False))
        self.assertEqual(noticed["sections"][-1]["current_request"]["repeat_notice"], COPY_NOTICE)
        self.assertEqual(plain["sections"][:-1], noticed["sections"][:-1])


if __name__ == "__main__":
    unittest.main()
