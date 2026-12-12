"""A small context never leaves the ending out (2026-12-11, owner intent: less memory means smaller pieces).

ai_job_f4ca3339a221 (Gemma 4 26B-A4B 4-bit on the built-in oMLX, 30 minutes, context 8,192): the history was already
cut to its last 16 lines and the ledger descriptions to the last three, yet the input of the ending call D8.2
(262 characters) reached 6,557 estimated tokens, 80 characters no longer fitted, and the job ended with
draft_context_insufficient and no ending. The ledger's IDs and closing states grow with every scene. The fixture is that
job's call 45 (the last sent call) as it was sent.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import copy
import json
import math
import unittest
from pathlib import Path

import server.app  # noqa: F401
from server.registry import deps
from server.modules.draft_call_fit import fit_dialogue_request
from server.modules.draft_dialogue_prompt import _recent_dialogue_context
from server.modules.draft_history_fit import (
    LEDGER_BOUNDED, LEDGER_BOUNDED_SOURCES, LEDGER_BOUNDED_STATES, MINIMUM_HISTORY_LINES, MINIMUM_PIECE_CHARACTERS,
    compact_ledger, fit_history,
)
from server.modules.llm_token_ratio import prompt_characters
from server.modules.ollama_context import DraftContextError

RECORD = json.loads((Path(__file__).parent / "fixtures" / "draft-26b-8k-ending.json").read_text(encoding="utf-8"))
SYSTEM = "s" * RECORD["systemCharacters"]
SECTIONS = {key: value for section in RECORD["sections"] for key, value in section.items()}
LINES = [{"character_id": row.split("|", 1)[0], "text": row.split("|", 1)[1]}
         for row in SECTIONS["accepted_dialogue_so_far"]["recent_complete_lines"].split("\n")]
LEDGER = SECTIONS["completion_ledger"]
# The recorded estimate of call 45 fixes the job's tokens per character.
RATIO = (RECORD["inputTokenEstimate"] - 128) / prompt_characters(SYSTEM, {"sections": RECORD["sections"]})


def _ending_user(start: int = 0, compacted: int = 0, requested: int = RECORD["failedRequested"]) -> dict:
    sections = copy.deepcopy(RECORD["sections"])
    for section in sections:
        if "accepted_dialogue_so_far" in section:
            section["accepted_dialogue_so_far"] = _recent_dialogue_context(
                LINES, {"A": "A", "B": "B"}, lines_first=True, start=start)
        if "completion_ledger" in section:
            section["completion_ledger"] = compact_ledger(LEDGER, compacted)
        if "current_packet" in section:
            for chapter in section["current_packet"]:
                chapter["final_conclusion"] = True
        if "current_request" in section:
            source = next(iter(section["current_request"]["source_target_characters"]))
            section["current_request"] = {
                "minimum_new_spoken_characters": math.floor(requested * .95),
                "target_new_spoken_characters": requested, "source_target_characters": {source: requested},
                "recommended_new_line_count": math.ceil(requested / 40),
                "maximum_new_spoken_characters": math.ceil(requested * 1.05),
                "source_recommended_line_count": {source: math.ceil(requested / 40)}}
    return {"sections": sections}


class SmallContextEndingTests(unittest.TestCase):
    def setUp(self) -> None:
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = {"jobContext": RECORD["context"], "tokensPerCharacter": RATIO}
        self.addCleanup(setattr, deps.DRAFT_LLM_THREAD_CONTEXT, "capability_profile", None)

    def test_the_recorded_call_is_reproduced(self) -> None:
        self.assertEqual(deps.estimate_llm_input_tokens(SYSTEM, {"sections": RECORD["sections"]}),
                         RECORD["inputTokenEstimate"])

    def test_as_sent_before_the_ending_did_not_fit(self) -> None:
        user = _ending_user(0, 0)  # what the earlier steps left: the last 16 lines, three ledger descriptions
        with self.assertRaises(DraftContextError):
            fit_dialogue_request(None, SYSTEM, user, RECORD["failedRequested"], 4096)

    def test_the_ending_fits_a_minimum_piece_with_a_bounded_ledger(self) -> None:
        user, start = fit_history(SYSTEM, _ending_user, LINES, ["D8.2"], RECORD["failedRequested"],
                                  ledger_entries=len(LEDGER["completed_sources"]))
        _, written, _ = fit_dialogue_request(None, SYSTEM, user, RECORD["failedRequested"], 4096)
        self.assertGreaterEqual(written, MINIMUM_PIECE_CHARACTERS)
        ledger = next(section["completion_ledger"] for section in user["sections"] if "completion_ledger" in section)
        self.assertEqual([item["source_id"] for item in ledger["completed_sources"]],
                         [item["source_id"] for item in LEDGER["completed_sources"][-LEDGER_BOUNDED_SOURCES:]])
        self.assertTrue(all(set(item) == {"source_id"} for item in ledger["completed_sources"]))
        self.assertEqual(ledger["earlier_completed_source_count"],
                         len(LEDGER["completed_sources"]) - LEDGER_BOUNDED_SOURCES)
        self.assertEqual(ledger["confirmed_closing_states"], LEDGER["confirmed_closing_states"][-LEDGER_BOUNDED_STATES:])
        self.assertEqual(ledger["completed_chapters"], LEDGER["completed_chapters"])
        self.assertLessEqual(start, len(LINES) - MINIMUM_HISTORY_LINES)  # the last lines always stay
        # The plan, the outline and the ending's own packet are never cut.
        for key in ("story_bible_and_global_outline", "current_packet", "request_settings"):
            self.assertEqual(next(section[key] for section in user["sections"] if key in section),
                             _ending_user()["sections"][[next(iter(s)) for s in RECORD["sections"]].index(key)][key])

    def test_a_call_with_room_keeps_its_ledger_and_history(self) -> None:
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile["jobContext"] = 16384
        user, start = fit_history(SYSTEM, _ending_user, LINES, ["D8.2"], RECORD["failedRequested"],
                                  ledger_entries=len(LEDGER["completed_sources"]))
        self.assertEqual(start, 0)
        ledger = next(section["completion_ledger"] for section in user["sections"] if "completion_ledger" in section)
        self.assertEqual(ledger, LEDGER)

    def test_bounding_is_only_the_last_resort(self) -> None:
        self.assertEqual(compact_ledger(LEDGER, 3), {**LEDGER, "completed_sources": [
            {"source_id": item["source_id"]} if index < 3 else item
            for index, item in enumerate(LEDGER["completed_sources"])]})
        self.assertNotIn("earlier_completed_source_count", compact_ledger(LEDGER, len(LEDGER["completed_sources"])))
        self.assertIn("earlier_completed_source_count", compact_ledger(LEDGER, LEDGER_BOUNDED))


if __name__ == "__main__":
    unittest.main()
