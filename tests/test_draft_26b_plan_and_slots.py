"""Built-in runtime plans and the last chapter's slots, from recorded runs (2026-12-11).

Gemma 4 26B-A4B 4-bit on the built-in oMLX. The 30-minute ai_job_2aca2b8c9db1 plan closed the record array after the
title and the two cast introductions, with no chapter, so the job fell back to the deterministic outline
(no_usable_chapter); the record array also ended without a chapter for both recorded Gemma 4 31B plans on the same
runtime. This is not a reading gap: there is no chapter to accept. The 60-minute ai_job_3b8b35164bb1 plan had eight
chapters of one scene each, so the app added 38 slots; the last chapter's four slots came after its closing scene and
the job's ending call (D8.5) was a slot: 17 lines, 10 dropped as copies of earlier lines, 189 of 600 characters.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path

import server.app  # noqa: F401
from server.modules.draft_plan_contracts import _partial_plan_records, draft_plan_contract, plan_from_records
from server.registry import deps

RECORD = json.loads((Path(__file__).parent / "fixtures" / "draft-26b-plan-and-slots.json").read_text(encoding="utf-8"))


def _chapters(scenes):
    return [{"objective": f"章{index + 1}の目的", "beats": [f"開始状態: 章{index + 1} / 目的: 場面 / 終了状態: 終わり"],
             "beat_weights": [weight]} for index, weight in enumerate(scenes)]


class BuiltInRuntimePlanTests(unittest.TestCase):
    def test_the_recorded_record_array_has_no_chapter(self) -> None:
        records, _ = _partial_plan_records(RECORD["recordsEndedEarly"])
        self.assertEqual(sorted({record["kind"] for record in records}), ["cast", "title"])
        self.assertEqual(plan_from_records(tuple(records))["chapters"], [])

    def test_the_built_in_runtime_gets_the_ordered_object_in_strict_form(self) -> None:
        schema = draft_plan_contract({"A", "B"}, tags=True, ordered_strict=True).transport_schema(True)
        self.assertEqual(list(schema["properties"]), ["title", "story", "ending", "chapters", "cast"])
        self.assertEqual(schema["required"], list(schema["properties"]))
        chapter = schema["properties"]["chapters"]["items"]
        self.assertEqual(chapter["required"], list(chapter["properties"]))
        self.assertNotIn("minItems", json.dumps(schema))

    def test_other_strict_transports_keep_the_record_array(self) -> None:
        schema = draft_plan_contract({"A", "B"}, tags=True).transport_schema(True)
        self.assertEqual(list(schema["properties"]), ["records"])
        # Ollama's native format is unchanged.
        self.assertIn("minItems", json.dumps(draft_plan_contract({"A", "B"}, tags=True).transport_schema(False)))

    def test_a_strict_ordered_object_is_read(self) -> None:
        content = json.dumps({
            "title": "題", "story": "話", "ending": [],
            "chapters": [{"index": 1, "title": "章", "objective": "目的",
                          "scenes": [{"purpose": "場面", "start": "始", "end": "終", "weight": "normal"}],
                          "opening": "", "closing": "", "novelty": ""}],
            "cast": [{"alias": "A", "role": "役", "text": "紹介"}]}, ensure_ascii=False)
        records, _ = _partial_plan_records(content)
        plan = plan_from_records(tuple(records))
        self.assertEqual(len(plan["chapters"]), 1)
        self.assertEqual(plan["title"], "題")


class LastChapterSlotTests(unittest.TestCase):
    def test_the_recorded_ending_was_a_slot(self) -> None:
        self.assertEqual(RECORD["scenesPerChapter60"], [1] * 8)
        self.assertEqual(RECORD["endingCall60"]["sources"], ["D8.5"])

    def test_the_script_ends_on_the_last_planned_scene(self) -> None:
        beats = deps.planned_draft_beats(_chapters(RECORD["weights60"]), 18240, source_capacity=400,
                                         short_framing=True)
        self.assertEqual(len(beats), 46)
        last = [beat for beat in beats if beat.chapter_index == 7]
        self.assertTrue(all(beat.text.startswith("技術スロット") for beat in last[:-1]))
        self.assertTrue(last[-1].text.startswith("開始状態: 章8"))
        self.assertEqual(beats[-1].source, "D8.5")
        # Earlier chapters still open with their planned scene.
        first = [beat for beat in beats if beat.chapter_index == 0]
        self.assertTrue(first[0].text.startswith("開始状態: 章1"))
        self.assertTrue(all(beat.text.startswith("技術スロット") for beat in first[1:]))

    def test_the_author_ending_stays_on_the_last_planned_scene(self) -> None:
        chapters = _chapters(["normal", "normal"])
        chapters[-1]["author_ending"] = {"text": "二人は約束を交わす。"}
        beats = deps.planned_draft_beats(chapters, 3000, source_capacity=400, short_framing=True)
        self.assertIn("必須終了条件", beats[-1].text)
        self.assertTrue(beats[-1].text.startswith("開始状態: 章2"))
        self.assertEqual(chapters[-1]["author_ending"]["id"], beats[-1].source)


if __name__ == "__main__":
    unittest.main()
