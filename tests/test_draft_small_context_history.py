"""A small context means smaller pieces and more calls, never a shorter script (2026-12-11).

ai_job_a2a8c5b263de (Gemma 4 26B-A4B 4-bit on the built-in oMLX, 30 minutes, context 8,192): the input grew from
5,297 to 6,518 estimated tokens in four calls (1,229 accepted characters), the output reservation fell from 1,408 to
720 tokens, and from the fifth call on every call failed with draft_context_insufficient: the job stopped at 1,384 of
9,120 characters. The history was never cut. The fixture keeps the recorded sizes of that job's fixed prompt and its
calls, the 232 accepted lines of ai_job_2aca2b8c9db1 (same model, cast and theme, 30 minutes) as the history of a
whole 30-minute script, and the first 23 completion-ledger entries of ai_job_3b8b35164bb1.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import math
import unittest
from pathlib import Path

import server.app  # noqa: F401
from server.registry import deps
from server.modules.draft_call_fit import fit_dialogue_request
from server.modules.draft_dialogue_prompt import _recent_dialogue_context
from server.modules.draft_history_fit import HISTORY_BLOCK_LINES, compact_ledger, fit_history
from server.modules.llm_token_ratio import prompt_characters
from server.modules.ollama_context import DraftContextError

RECORD = json.loads((Path(__file__).parent / "fixtures" / "draft-26b-small-context-history.json").read_text(
    encoding="utf-8"))
SYSTEM = "s" * RECORD["systemCharacters"]
LINES = [{"character_id": alias, "text": text, "development_id": source} for alias, text, source in RECORD["lines"]]
SIZES = RECORD["sectionCharacters"]


def _user(lines, start=0, ledger=(), compacted=0, requested=400, source="D9.1"):
    history = _recent_dialogue_context(lines, {"A": "A", "B": "B"}, lines_first=True, start=start) if lines else "（まだない）"
    full = {"completed_sources": list(ledger), "completed_chapters": [], "confirmed_closing_states": []}
    return {"sections": [
        {"request_settings": "r" * (SIZES["request_settings"] - 2)},
        {"story_bible_and_global_outline": "o" * (SIZES["story_bible_and_global_outline"] - 2)},
        {"accepted_dialogue_so_far": history},
        {"previous_chapter_state": "（最初の章。前章はない）"},
        {"current_packet": [{"beats": [f"{source}|" + "p" * (SIZES["current_packet"] - 40)], "final_conclusion": False}]},
        {"completion_ledger": compact_ledger(full, compacted)},
        {"current_request": {"minimum_new_spoken_characters": requested, "target_new_spoken_characters": requested,
                             "source_target_characters": {source: requested},
                             "recommended_new_line_count": math.ceil(requested / 36)}},
    ]}


# The recorded estimate of the first call (5,297 tokens) fixes the job's tokens per character.
RATIO = (RECORD["calls"][0]["inputTokenEstimate"] - 128) / prompt_characters(SYSTEM, _user([]))


class SmallContextHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = {"jobContext": RECORD["context"], "tokensPerCharacter": RATIO}
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = self.profile
        self.addCleanup(setattr, deps.DRAFT_LLM_THREAD_CONTEXT, "capability_profile", None)

    def fit(self, count: int, requested: int = 400):
        lines = LINES[:count]
        ledger = RECORD["ledger"][:max(1, len(RECORD["ledger"]) * count // len(LINES))]
        user, start = fit_history(
            SYSTEM, lambda start, compacted: _user(lines, start, ledger, compacted, requested), lines, ["D9.1"],
            requested, ledger_entries=len(ledger))
        _, written, output = fit_dialogue_request(None, SYSTEM, user, requested, 4096)
        return user, start, written, output

    def test_the_recorded_job_ran_out_of_context_after_four_calls(self) -> None:
        failed = [call for call in RECORD["calls"] if call["failed"] == "draft_context_insufficient"]
        self.assertEqual(failed[0]["call"], 5)
        self.assertEqual(sum(call["accepted"] for call in RECORD["calls"][:4]), 1229)
        self.assertLessEqual(RECORD["calls"][3]["outputTokenLimit"], 946)

    def test_without_cutting_the_history_a_whole_script_does_not_fit(self) -> None:
        with self.assertRaises(DraftContextError):
            fit_dialogue_request(None, SYSTEM, _user(LINES, ledger=RECORD["ledger"]), 400, 4096)

    def test_every_call_of_a_whole_script_fits_with_a_useful_piece(self) -> None:
        starts = []
        for count in range(8, len(LINES) + 1, 8):
            user, start, written, _ = self.fit(count)
            starts.append(start)
            self.assertGreaterEqual(written, 120, count)  # three or more lines; the scene continues in pieces
            history = user["sections"][2]["accepted_dialogue_so_far"]
            # The most recent block always stays; the plan and the outline are never cut.
            self.assertTrue(history["recent_complete_lines"].endswith(LINES[count - 1]["text"]))
            self.assertEqual(history["resent_recent_line_count"] + start, count)
            self.assertEqual(len(user["sections"][1]["story_bible_and_global_outline"]),
                             SIZES["story_bible_and_global_outline"] - 2)
        self.assertGreater(starts[-1], 0)
        # Sticky, in whole blocks: the history stays append-only between two cuts.
        self.assertEqual(starts, sorted(starts))
        self.assertTrue(all(start % HISTORY_BLOCK_LINES == 0 or start == count - HISTORY_BLOCK_LINES
                            for start, count in zip(starts, range(8, len(LINES) + 1, 8))))

    def test_the_omitted_lines_are_counted_and_all_characters_still_reported(self) -> None:
        user, start, _, _ = self.fit(len(LINES))
        history = user["sections"][2]["accepted_dialogue_so_far"]
        self.assertEqual(history["omitted_earlier_line_count"], start)
        self.assertEqual(history["accepted_spoken_characters"], sum(len(line["text"]) for line in LINES))

    def test_a_large_context_sends_the_whole_history(self) -> None:
        self.profile["jobContext"] = 32768
        user, start, _, _ = self.fit(len(LINES))
        self.assertEqual(start, 0)
        self.assertNotIn("omitted_earlier_line_count", user["sections"][2]["accepted_dialogue_so_far"])
        self.assertEqual(user["sections"][5]["completion_ledger"]["completed_sources"], RECORD["ledger"])

    def test_a_continued_scene_keeps_its_own_lines(self) -> None:
        lines = [*LINES, *({"character_id": "A", "text": "続きの台詞です。" * 3, "development_id": "D9.1"}
                           for _ in range(30))]
        user, start = fit_history(SYSTEM, lambda start, compacted: _user(lines, start, (), compacted), lines,
                                  ["D9.1"], 400)
        self.assertLessEqual(start, len(LINES))

    def test_compacting_the_ledger_keeps_the_scene_ids(self) -> None:
        ledger = {"completed_sources": RECORD["ledger"][:5], "completed_chapters": [1], "confirmed_closing_states": []}
        compacted = compact_ledger(ledger, 2)
        self.assertEqual([item["source_id"] for item in compacted["completed_sources"]],
                         [item["source_id"] for item in ledger["completed_sources"]])
        self.assertEqual(compacted["completed_sources"][:2], [{"source_id": item["source_id"]}
                                                              for item in ledger["completed_sources"][:2]])
        self.assertEqual(compacted["completed_sources"][2:], ledger["completed_sources"][2:])
        self.assertEqual(compacted["completed_chapters"], [1])


if __name__ == "__main__":
    unittest.main()
