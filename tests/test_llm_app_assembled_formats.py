"""App-assembled output formats and the parser that absorbs model differences (owner decision 2026-12-11).

Recorded outputs are copied from scena-data/debug/llm-drafts (2026-12-11): the Gemma 4 26B-A4B (llama.cpp) text
outline of ai_job_63c17cf1463e, the gemma4:31b (Ollama) relation rows of two profile-suggestion requests and the
end of ai_job_51d65f71a7ec dialogue-10. See decisions/App-assembled LLM output formats.md.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from typing import Any

from server.modules.draft_plan_contracts import _legacy_plan_records, draft_plan_contract, plan_from_records
from server.modules.draft_scoped_protocol import parse_scoped_dialogue
from server.modules.profile_relation_resolver import (
    build_address_registries, parse_relation_response, prompt_address_options, relation_record_contract,
    resolve_relation_records,
)
from test_draft_v5_tags import _dialogue, _perform, _request
from unittest.mock import patch
from server.app import normalize_draft_dialogue

# ai_job_63c17cf1463e plan-attempt-1.txt: no line template was shown, so the model invented this layout.
RECORDED_PLAN = "TITLE: 刻の再会、静寂の対話\n\nSTORY: \nかつて封印の儀を終え、長い眠りから覚めた巫女・ことはと、彼女を現代へと導いた考古科学者・御上悠希。数ヶ月の時を経て、結界の中の社で再会した二人が、変わりゆった世界と変わらぬ絆を確かめ合う。\n\nCAST_CONTEXT\nA: ことは：穏やかで慈愛に満ちた雰囲気を持つ封印の巫女。悠希との再会を静かに待ちわびている。\nB: 御上悠希：理知的でストイックな考古科学者。悠希は、ことはの存在を現代に繋ぎ止める守護者でもある。\n\nCHAPTER 1: 結界の静寂と再会の灯\n目的：再会の喜びと、それぞれの現在の状況（近況）の提示。\n開始状態：ことはが一人、社で静かに夜風を感じている。\n具体的展開：\n- 悠希が研究の合間を縫って、結界の中の社を訪れる。\n- 悠希が持ち帰った現代の「お茶」の香りと、彼女が好む「白桃」の話題。\n- 悠希が直面している、古代文明のデータ解析における新たな発見（進捗）の報告。\n終了状態：二人が並んで座り、互いの生存と健康を確かめ合う。\n新規性：悠希の専門的な研究状況と、ことはが現代の食べ物（白桃）に興味を持っていることの提示。\n継続条件：悠希が語る「研究の成果」が、単なる報告ではなく、二人の未来に関わるものであることを示唆する。\n\nCHAPTER 2: 記憶の断片と繋がる意志\n目的：過去の思い出の回想と、未来への決意の共有。\n開始状態：夜が深まり、静寂が二人を包む。\n具体的展開：\n- 悠希が以前、初めてことはを救出した際に交わした言葉を思い出す。\n- ことはが、自分が眠っていた間に失ったものへの寂しさと、悠希がくれた光への感謝を語る。\n- 悠希が、科学では解明できない「未知なるもの」への憧憬を、ことはの存在に重ねて吐露する。\n終了状態：二人が、共に歩む未来（災害の阻止に向けた協力）を再確認し、静かな夜を共にする。\n新規性：過去の救出劇の感情的な振り返りと、科学と霊力の融合という共通の目的の再定義。"
NAMES = {"A": "ことは", "B": "御上悠希"}
# character-profile-suggestion-request_2229c48cf52e and _18fa6b2a9ec4, relations-1.txt (0 relations accepted before).
RECORDED_RELATIONS = (
    ("RELATION:character_49aea3039a98:address(R1C1,h0):relationship(救出した対象であり、研究パートナー)",
     "救出した対象であり、研究パートナー"),
    ("RELATION:character_49aea3039a98:address:R1C1:h0:name:relationship:導き手と守護対象のような信頼関係",
     "導き手と守護対象のような信頼関係"),
)
# ai_job_51d65f71a7ec dialogue-10.txt, last rows: the response stopped at its output limit right after "::".
RECORDED_CUT_END = (
    "::SOURCE|D4.1\n"
    "NORMAL|A|……ええ……。……共に、……歩んで、いきましょう……。||tags=gentle, bright|base=gentle, bright|rate=1.05|gap=1.20"
    "|direction=穏やかに\n"
    "NORMAL|B|……はい……。……共に……。||tags=NONE|base=none|rate=1.00|gap=2.00|direction=静かに\n"
    "::"
)
OPTIONS: dict[str, Any] = {"allowed_speakers": {"A", "B"}, "speaker_aliases": {"A": "A", "B": "B"},
                           "expression_control": "tags"}


class TextOutlineTests(unittest.TestCase):
    def test_the_recorded_free_layout_keeps_story_casts_and_beats(self) -> None:
        plan = plan_from_records(tuple(_legacy_plan_records(RECORDED_PLAN, NAMES)))
        self.assertEqual(plan["title"], "刻の再会、静寂の対話")
        self.assertTrue(plan["story_bible"].startswith("かつて封印の儀を終え"))
        # "A: ことは：紹介" names the cast where the template has the role; the name is not kept as the role.
        self.assertEqual(plan["cast_contexts"]["A"], {
            "role": "登場人物", "description": "穏やかで慈愛に満ちた雰囲気を持つ封印の巫女。悠希との再会を静かに待ちわびている。"})
        self.assertEqual(set(plan["cast_contexts"]), {"A", "B"})
        first, second = plan["chapters"]
        self.assertEqual(first["beats"][0], "悠希が研究の合間を縫って、結界の中の社を訪れる。")
        self.assertEqual((len(first["beats"]), len(second["beats"])), (3, 3))
        self.assertEqual(first["continuity_requirements"], [
            "悠希が語る「研究の成果」が、単なる報告ではなく、二人の未来に関わるものであることを示唆する。"])
        self.assertTrue(all(chapter[key] for chapter in (first, second)
                            for key in ("objective", "opening_state", "closing_state", "novelty_requirement")))

    def test_the_template_rows_give_semantic_scenes_and_the_ending_quote(self) -> None:
        content = ("TITLE|雨宿り\nSTORY|二人が雨宿りで和解する。\nCAST_CONTEXT|A|先輩|面倒見のよい先輩。\nENDING|二人は傘を分け合った。\n"
                   "CHAPTER|1|軒下\nOBJECTIVE|誤解を解く\nOPENING|気まずい\nSCENE|雨に降られて軒下で会う|離れて立つ|目が合う\n"
                   "SCENE|謝る|黙っている|笑い合う\nCLOSING|笑い合う\nNOVELTY|本音を話す")
        records = _legacy_plan_records(content, {"A": "彩"})
        plan = plan_from_records(tuple(records))
        self.assertEqual(plan["ending_quotes"], ["二人は傘を分け合った。"])
        self.assertEqual(plan["cast_contexts"]["A"], {"role": "先輩", "description": "面倒見のよい先輩。"})
        chapter = plan["chapters"][0]
        self.assertEqual(chapter["semantic_scenes"], [
            {"purpose": "雨に降られて軒下で会う", "start": "離れて立つ", "end": "目が合う"},
            {"purpose": "謝る", "start": "黙っている", "end": "笑い合う"}])
        self.assertEqual(len(chapter["beats"]), 2)

    def test_the_legacy_suffix_shows_the_line_template(self) -> None:
        suffix = draft_plan_contract({"A"}).legacy_suffix
        for label in ("TITLE|", "STORY|", "CAST_CONTEXT|cast記号|", "CHAPTER|章番号|", "SCENE|", "ENDING|"):
            self.assertIn(label, suffix)


class RelationTests(unittest.TestCase):
    TARGET = {"id": "character_49aea3039a98", "name": "ことは", "missing_relation_fields": ["address", "relationship"],
              "source_cast": {"id": "character_49aea3039a98", "name": "ことは", "profile_details": {}}}

    def setUp(self) -> None:
        self.registries = build_address_registries([self.TARGET], {"secondPerson": ["あなた", "君"]})

    def test_recorded_colon_rows_are_accepted_through_the_advertised_registry(self) -> None:
        for content, relationship in RECORDED_RELATIONS:
            with self.subTest(content=content):
                parsed, _ = parse_relation_response(content, [self.TARGET], self.registries)
                self.assertEqual(parsed, {self.TARGET["id"]: {"address": "ことは", "relationship": relationship}})

    def test_the_short_target_id_and_the_template_row_resolve_and_unadvertised_ids_do_not(self) -> None:
        shown = prompt_address_options(self.TARGET, self.registries[self.TARGET["id"]], "T1")
        self.assertEqual(shown["id"], "T1")
        parsed, _ = parse_relation_response("RELATION|T1|関係性|恩人\nRELATION|T1|呼び方候補|R1C1|h1|name",
                                            [self.TARGET], self.registries)
        self.assertEqual(parsed, {self.TARGET["id"]: {"relationship": "恩人", "address": "ことはさん"}})
        parsed, manifest = parse_relation_response("RELATION:T1:address(R9C9,h0)", [self.TARGET], self.registries)
        self.assertEqual((parsed, manifest[0]["status"]), ({}, "rejected"))
        record = {"target": "T1", "relationship": "恩人", "candidate": None, "custom": None, "honorific": None, "basis": None}
        accepted, _ = resolve_relation_records([record], [self.TARGET], self.registries)
        self.assertEqual(accepted, {self.TARGET["id"]: {"relationship": "恩人"}})
        self.assertIn("RELATION|対象ID|関係性|", relation_record_contract([self.TARGET], self.registries).legacy_suffix)


class OwnedDevelopmentTests(unittest.TestCase):
    def owned(self, content: str, source: str = "D2.2") -> list[dict[str, Any]]:
        return parse_scoped_dialogue(content, owned_source=source, **OPTIONS)["lines"]

    def test_any_end_marker_completes_the_owned_development_and_the_app_assigns_its_id(self) -> None:
        for content in ("::D2.2|\nA|はい。||rate=1.0\n::D2.2_END|", "::SOURCE|D2.1\nA|はい。\n::SOURCE_END|D2.1",
                        "A|はい。\n::END", "::SOURCE|D2.2\nA|はい。\n::SOURCE_END|", "A|はい。\n::source_end"):
            with self.subTest(content=content):
                lines = self.owned(content)
                self.assertEqual([(line["development_id"], line.get("source_complete")) for line in lines], [("D2.2", True)])

    def test_the_recorded_cut_off_end_is_not_a_completion_and_its_lines_stay(self) -> None:
        lines = self.owned(RECORDED_CUT_END, "D4.1")
        self.assertEqual(len(lines), 2)
        self.assertFalse(any(line.get("source_complete") for line in lines))

    def test_a_second_development_is_not_taken_and_line_records_keep_their_end(self) -> None:
        lines = self.owned("::SOURCE|D2.2\nA|はい。\n::SOURCE|D3.1\nB|次の場面。\n::SOURCE_END|D3.1")
        self.assertEqual([line["text"] for line in lines], ["はい。"])
        self.assertFalse(lines[0].get("source_complete"))
        records = self.owned("::LINE A\nTEXT|はい。\n::END")
        self.assertEqual([(line["text"], line.get("source_complete")) for line in records], [("はい。", None)])

    def test_a_section_named_with_the_owned_id_wins_over_an_earlier_development(self) -> None:
        # Review repro: the model first repeated the previous development, then wrote the requested one.
        content = ("::SOURCE|D1.1\nA|前の展開の台詞\n::SOURCE_END|D1.1\n"
                   "::SOURCE|D1.2\nA|本来の台詞\n::SOURCE_END|D1.2")
        lines = self.owned(content, "D1.2")
        self.assertEqual([(line["text"], line["development_id"], line.get("source_complete")) for line in lines],
                         [("本来の台詞", "D1.2", True)])
        unfinished = self.owned("::SOURCE|D1.1\nA|前の展開の台詞\n::SOURCE_END|D1.1\n::SOURCE|D1.2\nA|本来の台詞",
                                "D1.2")
        self.assertEqual([(line["text"], line.get("source_complete")) for line in unfinished], [("本来の台詞", None)])

    def test_without_an_owned_source_the_marker_ids_still_decide(self) -> None:
        lines = parse_scoped_dialogue("::SOURCE|D2.1\nA|はい。\n::SOURCE_END|D2.1", **OPTIONS)["lines"]
        self.assertEqual((lines[0]["development_id"], lines[0]["source_complete"]), ("D2.1", True))


class DialogueFormatTests(unittest.TestCase):
    def test_a_tags_text_call_without_cues_has_no_row_type_and_no_base_field(self) -> None:
        _, sent = _dialogue(_request())
        system = sent["system"]
        self.assertNotIn("NORMAL|", system)
        self.assertNotIn("行頭種別", system)
        self.assertIn("例: A|今日はどうしたの？||tags=gentle@line_start|rate=1.00", system)
        self.assertNotIn("base=", system)
        _, cued = _dialogue(_request(simultaneous_cues=True))
        self.assertIn("NORMAL|A|台詞本文||tags=calm@line_start", cued["system"])
        self.assertNotIn("行頭種別は行頭種別は", cued["system"])

    def test_both_row_shapes_parse(self) -> None:
        for response in ("A|おはよう。||tags=calm@line_start|rate=1.1", "NORMAL|A|おはよう。||tags=calm@line_start|rate=1.1"):
            with self.subTest(response=response):
                parsed, _ = _dialogue(_request(), response)
                self.assertEqual([line["text"] for line in parsed["lines"]], ["おはよう。"])

    def test_the_json_example_shows_no_normal_cue_and_ollama_leaves_out_only_an_empty_cue(self) -> None:
        for strict in (False, True):
            with self.subTest(strict=strict), \
                    patch("server.modules.draft_dialogue._schema_stream_enabled", return_value=True), \
                    patch("server.modules.draft_dialogue_prompt.strict_transport", return_value=strict):
                _, sent = _dialogue(_request(simultaneous_cues=True))
                example = sent["system"].split("例: ")[-1].splitlines()[0]
                self.assertNotIn('"cue":"NORMAL"', example)
                self.assertNotIn("base", json.loads(example)["developments"][0]["lines"][0])
                self.assertEqual('"cue":null' in example, strict)
                for line in json.loads(example)["developments"][0]["lines"]:
                    self.assertLessEqual({"speaker", "text", "tags", "rate", "gap", "direction"}, set(line))

    def test_the_line_start_tag_or_a_bare_delivery_tag_becomes_the_base_and_a_written_base_still_wins(self) -> None:
        cases = {"A|おはよう。||tags=calm, deadpan@line_start;shy@おはよう|rate=1.1": (["calm", "deadpan"], "[shy]おはよう。"),
                 "A|おはよう。||tags=gentle|rate=1.1": (["gentle"], "おはよう。"),
                 "A|おはよう。||tags=calm@line_start|base=shy|rate=1.1": (["shy"], "[calm]おはよう。")}
        for response, expected in cases.items():
            with self.subTest(response=response):
                parsed, _ = _dialogue(_request(), response)
                raw = {**parsed, "lines": [{**line, "character_id": "cast-a"} for line in parsed["lines"]]}
                lines = normalize_draft_dialogue(raw, permitted={"cast-a", "cast-b"}, character_name_to_id={},
                                                 chapter_index=0)["lines"]
                directed, _ = _perform(_request(), lines)
                self.assertEqual((directed[0]["baseDelivery"], directed[0]["text"]), expected)


if __name__ == "__main__":
    unittest.main()
