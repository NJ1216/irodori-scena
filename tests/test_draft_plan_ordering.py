"""The plan's structure survives a gemma4 12b (Ollama) plan that ends early or is cut, from recorded outputs.

Recorded 2026-12-11 (gemma4:12b-mlx, Ollama format, 5-minute jobs): in 6 of 10 plans the record array ended after the
cast introductions (or the title) with no chapter, well under the 2048-token limit, so the job fell back to the
deterministic outline titled 「生成台本」. Real LLM calls are not made here.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from server.app import DraftRequest, create_draft_plan
from server.modules.draft_dialogue import dialogue_finish_reason
from server.modules.draft_plan_contracts import draft_plan_contract, plan_from_records
from server.modules.llm_contracts import LlmContractResult, LlmTransportResult, merge_record_fields
from server.plan_protocol_variants import PLAN_LINE_TEMPLATE, parse_plan_protocol

# ai_job_8a3b9f367745/plan-attempt-1.txt, verbatim: the model closed the array after the cast (done, 160 tokens).
RECORDED_CAST_ONLY = """{"records": [
  {"kind": "cast", "alias": "A", "role": "封印の巫女", "text": "ことは。数千年の眠りから目覚めた、穏やかで慈愛に満ちた巫女。現代の価値観に戸惑いながらも、揺るぎない芯の強さで悠希と向き合う。"},
  {"kind": "cast", "alias": "B", "role": "考古科学者", "text": "御上悠希。理知的でストイックな考古学者。ことはを救い出したことで、彼女の知恵と歴史を解き明かすための研究に情熱を注ぐ。"}
]}"""

# ai_job_fc4b1d6ab8bb/plan-attempt-1.txt: chapter 1 written as two records (fields, then scenes) and one scene
# repeated until the token limit. The repetition is shortened here; the cut mid-scene is as recorded.
_FIRST_SCENE = ('{"purpose": "再会の喜びと、現在の生活の報告", "start": "ことの戸惑いと喜びが混ざった表情から始まる", '
                '"end": "ことの現在の生活における小さな困難と、それに対する悠希の共感を確認した状態"}')
_LOOP_SCENE = ('{"purpose": "ことの戸惑いと喜びが混ざった表情から始まる", "start": "ことの戸惑いと喜びが混ざった表情から始まる", '
               '"end": "ことの現在の生活における小さな困難と、それに対する悠希の共感を確認した状態"}')
RECORDED_SPLIT_CHAPTER = (
    '{"records": [\n  {"kind": "title", "text": "再会の静寂と、刻まれた記憶"},\n'
    '  {"kind": "chapter", "index": 1, "title": "再会の挨拶と、揺らぐ現代の風景", "objective": "再会した喜びを分かち合い、'
    'ことの現在の戸惑いと悠希の献身的なサポートを再確認する", "opening": "久しぶりに顔を合わせたことの、戸惑いと喜びが'
    '混ざった表情から始まる", "closing": "ことの現在の生活における小さな困難と、それに対する悠希の共感を確認した状態"},\n'
    '  {"kind": "chapter", "index": 1, "title": "再会の挨拶と、揺らぐ現代の風景", "scenes": [\n    '
    + ",\n    ".join([_FIRST_SCENE, *[_LOOP_SCENE] * 5])
    + ',\n    {"purpose": "ことの戸惑いと喜びが混ざった表情から始まる", "start": "ことの戸惑いと喜びが混ざっ'
)

# The recorded Claude Sonnet 5.5 plan of the same theme (ai_job_c38d073cdeb2), laid out as the ordered plan object.
ORDERED_PLAN = {
    "title": "夜風の縁側にて",
    "story": "しばらく会えずにいたことはと悠希が、結界の中の社の縁側で再会する。",
    "ending": [],
    "chapters": [
        {"index": 1, "title": "縁側の再会", "objective": "再会の喜びを交わし、互いの近況を具体的な出来事で伝え合う。",
         "scenes": [
             {"purpose": "久々に社を訪れた悠希をことはが迎え、再会を喜び合う。", "start": "悠希が結界の門をくぐる。",
              "end": "二人が白桃を前に落ち着いて座る。"},
             {"purpose": "悠希は古文書の一節が読み解けた成果を、ことはは庭に咲いた夜の花を語る。",
              "start": "白桃を分け合いながら、悠希が研究の近況を話し始める。", "end": "話題が出会いの日の思い出へ向かう。"}],
         "opening": "悠希が結界をくぐり、久しぶりの対面を迎える。", "closing": "話題が二人の出会った日の記憶へと移る。"},
        {"index": 2, "title": "思い出と約束", "objective": "出会いの日の思い出を語り、ことはの本音と二人の約束で締める。",
         "scenes": [
             {"purpose": "ことはが一人だけ生き残った悲しさを初めて素直に口にする。", "start": "二人が発掘の日の記憶を振り返り始める。",
              "end": "悠希がそれを静かに受け止める。"},
             {"purpose": "悠希は、これからも共に進むと約束する。", "start": "悠希が自分の思いを言葉にして返す。",
              "end": "二人が約束を交わし、夜風の縁側で別れの挨拶をする。"}]},
    ],
    "cast": [
        {"alias": "A", "role": "封印の巫女", "text": "ことはは、数千年の封印から目覚めた穏やかな巫女。"},
        {"alias": "B", "role": "考古科学者", "text": "悠希は、ことはを氷の眠りから発見した理知的な考古科学者。"},
    ],
}


def _plan(content: str, *, tags: bool = True) -> tuple[dict, bool]:
    contract = draft_plan_contract({"A", "B"}, tags=tags)
    rows, partial = contract.record_extractor(content)
    records, _ = merge_record_fields(rows, contract)
    return plan_from_records(tuple(records)), partial


class OrderedPlanSchemaTests(unittest.TestCase):
    def test_ollama_tags_format_forces_the_structure_before_the_cast_introductions(self) -> None:
        schema = draft_plan_contract({"A", "B"}, tags=True).transport_schema(False)
        order = ["title", "story", "ending", "chapters", "cast"]
        self.assertEqual(list(schema["properties"]), order)
        self.assertEqual(schema["required"], order)  # a constrained decoder cannot close the object after the cast
        chapters = schema["properties"]["chapters"]
        self.assertEqual(chapters["minItems"], 1)
        self.assertEqual(chapters["items"]["required"], ["index", "title", "objective", "scenes"])
        self.assertEqual(schema["properties"]["cast"]["items"]["properties"]["alias"]["enum"], ["A", "B"])

    def test_strict_transports_and_emoji_jobs_keep_the_record_array(self) -> None:
        tags = draft_plan_contract({"A"}, tags=True)
        self.assertEqual(list(tags.transport_schema(True)["properties"]), ["records"])
        self.assertEqual(list(draft_plan_contract({"A"}).transport_schema(False)["properties"]), ["records"])

    def test_recorded_cast_only_plan_has_no_chapter_to_accept(self) -> None:
        plan, partial = _plan(RECORDED_CAST_ONLY)
        self.assertFalse(partial)
        self.assertEqual(plan["chapters"], [])  # nothing to salvage: the format, not the parser, has to prevent it
        self.assertEqual(set(plan["cast_contexts"]), {"A", "B"})


class OrderedPlanAcceptanceTests(unittest.TestCase):
    def test_complete_ordered_plan_is_accepted(self) -> None:
        plan, partial = _plan(json.dumps(ORDERED_PLAN, ensure_ascii=False))
        self.assertFalse(partial)
        self.assertEqual(plan["title"], "夜風の縁側にて")
        self.assertEqual([len(chapter["beats"]) for chapter in plan["chapters"]], [2, 2])
        self.assertEqual(plan["cast_contexts"]["B"]["role"], "考古科学者")

    def test_cut_in_the_cast_keeps_every_chapter_and_the_closed_introduction(self) -> None:
        content = json.dumps(ORDERED_PLAN, ensure_ascii=False)
        cut = content[:content.index("悠希は、ことはを氷")]
        plan, partial = _plan(cut)
        self.assertTrue(partial)
        self.assertEqual([chapter["title"] for chapter in plan["chapters"]], ["縁側の再会", "思い出と約束"])
        self.assertEqual(list(plan["cast_contexts"]), ["A"])  # B's unfinished text is not guessed

    def test_cut_in_a_scene_keeps_the_closed_scenes_of_that_chapter(self) -> None:
        content = json.dumps(ORDERED_PLAN, ensure_ascii=False)
        plan, partial = _plan(content[:content.index("これからも共に進む")])
        self.assertTrue(partial)
        self.assertEqual(len(plan["chapters"]), 2)
        self.assertEqual(len(plan["chapters"][1]["beats"]), 1)
        self.assertEqual(plan["cast_contexts"], {})

    def test_create_draft_plan_uses_a_cut_ordered_plan_without_fallback(self) -> None:
        content = json.dumps(ORDERED_PLAN, ensure_ascii=False)
        cut = content[:content.index('"cast"') + 12]

        def complete(request, *, contract, **_kwargs):
            rows, truncated = contract.record_extractor(cut)
            records, manifest = merge_record_fields(rows, contract)
            return LlmContractResult(tuple(records), "schema", cut, tuple(manifest),
                                     LlmTransportResult(content=cut, finish_reason="length", partial=truncated))
        request = DraftRequest(base_url="http://127.0.0.1:9", model="gemma4:12b-mlx", provider="ollama",
                               character_ids=["a", "b"], target_minutes=5, theme="久しぶりに再会した二人が語り合う。")
        with patch("server.modules.llm_completion_service.complete_records", side_effect=complete) as fake:
            plan = create_draft_plan(request, cast_context=[{"cast": "A", "name": "ことは"}, {"cast": "B", "name": "御上悠希"}],
                                     chunk_count=2, target_characters=1_520, token_budget=2_048,
                                     debug_directory=Path("/tmp"))
        self.assertEqual(fake.call_count, 1)
        self.assertFalse(plan["_planning_fallback_used"])
        self.assertEqual(plan["title"], "夜風の縁側にて")
        self.assertEqual(plan["chapters"][1]["title"], "思い出と約束")


class RecordArrayRepairTests(unittest.TestCase):
    def test_recorded_split_chapter_is_one_chapter_and_a_repeated_scene_counts_once(self) -> None:
        plan, partial = _plan(RECORDED_SPLIT_CHAPTER)
        self.assertTrue(partial)
        self.assertEqual(len(plan["chapters"]), 1)
        chapter = plan["chapters"][0]
        self.assertTrue(chapter["objective"].startswith("再会した喜びを分かち合い"))
        self.assertEqual(len(chapter["beats"]), 2)  # the first scene and one copy of the looped one
        self.assertEqual(plan["title"], "再会の静寂と、刻まれた記憶")

    def test_same_index_with_its_own_objective_stays_a_separate_chapter(self) -> None:
        plan = plan_from_records((
            {"kind": "chapter", "index": 1, "title": "一", "objective": "目的一", "scenes": [{"purpose": "場面一"}]},
            {"kind": "chapter", "index": 1, "title": "二", "objective": "目的二", "scenes": [{"purpose": "場面二"}]},
        ))
        self.assertEqual([chapter["title"] for chapter in plan["chapters"]], ["一", "二"])


class LinePlanOrderTests(unittest.TestCase):
    def test_line_template_puts_chapters_before_the_cast_introductions(self) -> None:
        self.assertLess(PLAN_LINE_TEMPLATE.index("STORY|"), PLAN_LINE_TEMPLATE.index("CHAPTER|"))
        self.assertLess(PLAN_LINE_TEMPLATE.index("SCENE|"), PLAN_LINE_TEMPLATE.index("CAST_CONTEXT|"))

    def test_cast_context_after_the_chapters_is_read(self) -> None:
        plan = parse_plan_protocol("TITLE|雨宿り\nCHAPTER|1|軒下\nOBJECTIVE|和解する\nSCENE|謝る|雨|傘を分ける\n"
                                   "CAST_CONTEXT|A|先輩|面倒見のよい先輩。")
        self.assertEqual(plan["cast_contexts"], {"A": {"role": "先輩", "description": "面倒見のよい先輩。"}})
        self.assertEqual(plan["chapters"][0]["title"], "軒下")


class DegenerationStopLabelTests(unittest.TestCase):
    def test_app_stopped_stream_is_not_an_interrupted_stream(self) -> None:
        # ai_job_48d675a76a9e dialogue-03: a run of 「……。」 was stopped by the app; the transport saw no final event.
        stopped = LlmTransportResult(content="", finish_reason="missing_terminal_event", partial=True,
                                     warnings=("degeneration_stop",))
        self.assertEqual(dialogue_finish_reason(stopped), "degeneration_stop")
        dropped = LlmTransportResult(content="", finish_reason="missing_terminal_event", partial=True)
        self.assertEqual(dialogue_finish_reason(dropped), "missing_terminal_event")


if __name__ == "__main__":
    unittest.main()
