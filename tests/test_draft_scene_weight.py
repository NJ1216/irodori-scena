"""Scene weights from the plan become planned character shares (owner approval 2026-12-11).

The plan model picks light / normal / climax per scene; the app turns them into shares that still sum to the duration
target. A missing or unreadable weight is normal, so a plan without weights is allocated exactly as before. No real
LLM calls are made here.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from server.app import DraftRequest, create_draft_plan
from server.modules.draft_forward_job import _packet_context
from server.modules.draft_packets import _allocated, planned_draft_beats
from server.modules.draft_plan_contracts import draft_plan_contract, plan_from_records
from server.modules.draft_scene_weight import scene_weight, weighted_allocation
from server.modules.llm_contracts import LlmContractResult, LlmTransportResult, merge_record_fields
from server.plan_protocol_variants import PLAN_LINE_TEMPLATE, PLAN_LINE_TEMPLATE_WEIGHTED
from test_draft_ending_reserve import RECORD, _replay, _run

PLAN = {"title": "夜風の縁側にて", "story": "再会した二人が約束を交わす。", "ending": [], "chapters": [
    {"index": 1, "title": "縁側の再会", "objective": "再会を喜ぶ", "scenes": [
        {"purpose": "挨拶", "start": "門前", "end": "縁側に座る", "weight": "normal"},
        {"purpose": "近況", "start": "縁側", "end": "白桃を食べる", "weight": "light"}]},
    {"index": 2, "title": "思い出と約束", "objective": "約束する", "scenes": [
        {"purpose": "封印の記憶", "start": "夜風", "end": "涙をこぼす", "weight": "climax"},
        {"purpose": "約束", "start": "涙", "end": "手を取り合う", "weight": "normal"}]}],
    "cast": [{"alias": "A", "role": "巫女", "text": "ことは。"}, {"alias": "B", "role": "科学者", "text": "悠希。"}]}


def _plan(content: str, *, tags: bool = True) -> dict:
    contract = draft_plan_contract({"A", "B"}, tags=tags)
    rows, _ = contract.record_extractor(content)
    records, _ = merge_record_fields(rows, contract)
    return plan_from_records(tuple(records))


def _shares(chapters, target: int) -> dict[str, int]:
    return {beat.source: beat.target_characters
            for beat in planned_draft_beats(chapters, target, source_capacity=900, short_framing=True)}


class WeightReadingTests(unittest.TestCase):
    def test_spellings_are_read_and_anything_else_is_normal(self) -> None:
        cases = {"light": "light", "軽い": "light", "「軽め」": "light", "Climax": "climax", "山場": "climax",
                 "クライマックス": "climax", " normal ": "normal", "普通": "normal", "標準": "normal",
                 None: "normal", "1.5": "normal", "重要": "normal", 2: "normal"}
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(scene_weight(value), expected)


class AllocationTests(unittest.TestCase):
    def test_all_normal_is_the_even_split(self) -> None:
        for total, count in ((1000, 3), (1043, 7), (5, 2)):
            self.assertEqual(weighted_allocation(total, ["normal"] * count, 900), _allocated(total, count))

    def test_weights_change_the_shares_and_keep_the_total(self) -> None:
        parts = weighted_allocation(1240, ["light", "normal", "climax"], 900)
        self.assertEqual(sum(parts), 1240)
        self.assertEqual(parts, [240, 400, 600])

    def test_a_share_over_the_capacity_goes_to_the_other_scenes(self) -> None:
        parts = weighted_allocation(2000, ["climax", "light", "light"], 900)
        self.assertEqual(parts[0], 900)
        self.assertEqual(sum(parts), 2000)


class PlannedShareTests(unittest.TestCase):
    CHAPTERS = [{"beats": ["a", "b", "c"]}, {"beats": ["d", "e", "f"]}]

    def test_missing_or_unreadable_weights_allocate_as_before(self) -> None:
        before = _shares(self.CHAPTERS, 1520)
        weighted = [{**chapter, "beat_weights": ["normal", "???"]} for chapter in self.CHAPTERS]
        self.assertEqual(_shares(weighted, 1520), before)
        self.assertEqual(before, {"D1.1": 160, "D1.2": 240, "D1.3": 240, "D2.1": 240, "D2.2": 240, "D2.3": 400})

    def test_weights_move_characters_between_middle_scenes(self) -> None:
        chapters = [{"beats": ["a", "b", "c"], "beat_weights": ["light", "light", "climax"]},
                    {"beats": ["d", "e", "f"], "beat_weights": ["normal", "normal", "normal"]}]
        shares = _shares(chapters, 1520)
        self.assertEqual(shares["D1.1"], 160)  # the opening keeps its fixed share
        self.assertLess(shares["D1.2"], shares["D2.1"])
        self.assertGreater(shares["D1.3"], shares["D2.1"])
        self.assertEqual(sum(shares.values()), 1520)

    def test_the_ending_is_weighted_within_one_call(self) -> None:
        beats = [f"場面{index}" for index in range(12)]  # enough scenes for 30 minutes, so no slot is added

        def weighted(last):
            return _shares([{"beats": beats, "beat_weights": ["normal"] * 11 + [last]}], 9120)
        light, normal, climax = weighted("light"), _shares([{"beats": beats}], 9120), weighted("climax")
        self.assertEqual((light["D1.12"], normal["D1.12"], climax["D1.12"]), (360, 600, 900))
        for shares in (light, normal, climax):
            self.assertEqual(sum(shares.values()), 9120)


class WeightedEndingProtectionTests(unittest.TestCase):
    def test_a_two_times_overrun_still_asks_for_the_weighted_ending_share(self) -> None:
        weights = [["normal", "climax", "light"]] * 7 + [["normal", "climax"]]
        chapters = [{"beats": ["x"] * count, "beat_weights": chapter}
                    for count, chapter in zip(RECORD["chapters"], weights)]
        run = _run()
        run.planned_targets = _shares(chapters, RECORD["target"])
        self.assertEqual(run.planned_targets["D8.2"], 900)
        requests = _replay(run, lambda _, requested: [(45, "1.00", None)] * round(2 * requested / 45))
        self.assertEqual(requests[-1], ("D8.2", 900))
        self.assertEqual(len(requests), 23)


class PlanAcceptanceTests(unittest.TestCase):
    def test_the_ordered_plan_carries_each_scene_weight(self) -> None:
        plan = _plan(json.dumps(PLAN, ensure_ascii=False))
        self.assertEqual([chapter["beat_weights"] for chapter in plan["chapters"]],
                         [["normal", "light"], ["climax", "normal"]])

    def test_a_missing_or_cut_weight_keeps_the_scene_as_normal(self) -> None:
        content = json.dumps(PLAN, ensure_ascii=False)
        cut = content[:content.index('"weight": "climax"') + len('"weight": "cli')]
        plan = _plan(cut)
        self.assertEqual(plan["chapters"][1]["beat_weights"], ["normal"])
        self.assertEqual(len(plan["chapters"][1]["beats"]), 1)

    def test_the_line_template_reads_a_fourth_column(self) -> None:
        contract = draft_plan_contract({"A", "B"}, tags=True)
        records = contract.legacy_parser("TITLE|雨宿り\nCHAPTER|1|軒下\nOBJECTIVE|和解する\n"
                                         "SCENE|謝る|雨|傘を分ける|山場\nSCENE|笑う|傘|帰る\n")
        plan = plan_from_records(tuple(records))
        self.assertEqual(plan["chapters"][0]["beat_weights"], ["climax", "normal"])

    def test_only_tags_jobs_are_asked_for_weights(self) -> None:
        tags, emoji = draft_plan_contract({"A"}, tags=True), draft_plan_contract({"A"})
        ordered_scene = tags.transport_schema(False)["properties"]["chapters"]["items"]["properties"]["scenes"]["items"]
        self.assertEqual(list(ordered_scene["properties"]), ["purpose", "start", "end", "weight"])
        self.assertEqual(ordered_scene["properties"]["weight"]["enum"], ["light", "normal", "climax"])
        strict = json.dumps(tags.transport_schema(True), ensure_ascii=False)
        self.assertIn('"weight"', strict)
        self.assertNotIn('"weight"', json.dumps(emoji.transport_schema(False), ensure_ascii=False))
        self.assertEqual((tags.legacy_suffix, emoji.legacy_suffix), (PLAN_LINE_TEMPLATE_WEIGHTED, PLAN_LINE_TEMPLATE))

    def test_create_draft_plan_asks_in_japanese_and_keeps_the_weights(self) -> None:
        content = json.dumps(PLAN, ensure_ascii=False)
        systems = []

        def complete(request, *, contract, system, **_kwargs):
            systems.append(system)
            rows, truncated = contract.record_extractor(content)
            records, manifest = merge_record_fields(rows, contract)
            return LlmContractResult(tuple(records), "schema", content, tuple(manifest),
                                     LlmTransportResult(content=content, finish_reason="stop", partial=truncated))
        request = DraftRequest(base_url="http://127.0.0.1:9", model="gemma4:12b-mlx", provider="ollama",
                               character_ids=["a", "b"], target_minutes=5, theme="再会した二人が語り合う。",
                               expression_control="tags")
        with patch("server.modules.llm_completion_service.complete_records", side_effect=complete):
            plan = create_draft_plan(request, cast_context=[{"cast": "A", "name": "ことは"}, {"cast": "B", "name": "悠希"}],
                                     chunk_count=2, target_characters=1_520, token_budget=2_048,
                                     debug_directory=Path("/tmp"))
        self.assertIn("山場", systems[0])
        self.assertEqual([chapter["beat_weights"] for chapter in plan["chapters"]],
                         [["normal", "light"], ["climax", "normal"]])

    def test_a_dropped_empty_scene_does_not_shift_the_weights(self) -> None:
        from server.modules.draft_planning import _normalized_draft_chapter
        raw = {"title": "一", "objective": "目的", "beats": ["導入", "  ", "山場", "締め"],
               "beat_weights": ["light", "normal", "climax"]}
        chapter = _normalized_draft_chapter(raw, 1)
        self.assertEqual(chapter["beats"], ["導入", "山場", "締め"])
        self.assertEqual(chapter["beat_weights"], ["light", "climax", "normal"])

    def test_the_dialogue_packet_does_not_carry_the_weights(self) -> None:
        chapters = [{"title": "一", "beats": ["a"], "beat_weights": ["climax"]}]
        packet = _packet_context(chapters, ["D1.1|a"], {"D1.1": 0})
        self.assertNotIn("beat_weights", packet[0])


if __name__ == "__main__":
    unittest.main()
