"""Gemma 4 26B-A4B (llama.cpp, OpenAI-compatible card) after the line-start-tag format of 2026-12-11, recorded on DEV.

Recorded jobs: ai_job_455db9ae3fc6 (5 min) and ai_job_abc3990d8fe6 (30 min); rows below are copied from the raw answers
(trimmed). The model dropped "||tags=" and glued the line-start record to the spoken text; the accepted text then went
back to the next call as recent lines and the slip spread to almost every call. The record goes to tags, a bare anchor
is dropped and the text stays verbatim. The plan answers had title, chapters and scenes but were read as no chapter.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

from server.app import normalize_draft_dialogue
from server.modules.draft_plan_contracts import _legacy_plan_records, plan_from_records
from server.modules.tag_record_text_tail import split_glued_tag_record
from test_draft_gemma26b_recorded import legacy_lines
from test_draft_v5_tags import _dialogue, _perform, _request

# ai_job_abc3990d8fe6 dialogue-02.txt: ",TAG@line_start" right before the fields.
COMMA_RECORD = (
    "::D1.2|\n"
    "A|はい、お待ちくださいね。……少し、お湯が沸くのを待ちましょうか。,calm@line_start|rate=1.05|gap=1.20|direction=穏やかに\n"
    "B|変わったこと……？　それは、気になるわね。何か、新しい力でも現れたの？,curious@line_start|rate=1.10|gap=0.60"
    "|direction=興味津々に身を乗り出して\n"
    "::SOURCE_END|"
)
# ai_job_455db9ae3fc6 dialogue-04.txt: a bare anchor before a written tags field.
BARE_MARK_WITH_TAGS = (
    "::SOURCE|D2.2\n"
    "B|……あ。……すみません、少し、言葉が過ぎました。@line_start|tags=shy@line_start|rate=1.05|gap=0.80"
    "|direction=少し照れたように\n"
    "::SOURCE_END|D2.2"
)
# ai_job_455db9ae3fc6 dialogue-03.txt: a bare anchor, and the tags written into direction.
BARE_MARK_DIRECTION_TAGS = (
    "::SOURCE|D2.1\n"
    "B|……その文献、まだ手元にあります。……今から、一緒に見てもらえませんか？@line_start|rate=1.05|gap=0.50"
    "|direction=serious, hesitant\n"
    "A|……分からない、とは言えません。……ですが、ただ座って待っているわけにはいきませんね。@line_start|rate=1.00"
    "|gap=0.50|direction=determined@line_end\n"
    "::SOURCE_END|D2.1"
)
# ai_job_abc3990d8fe6 dialogue-08.txt, -15.txt, -16.txt: no "tags=" key, and tags after the anchor.
UNKEYED_RECORDS = (
    "::SOURCE|D4.2\n"
    "B|……見て、この波形。……ただの変動じゃないわ。||serious@line_start|rate=1.10|gap=1.00|direction=冷静に分析する\n"
    "B|……決めたわ。この共鳴が、私たちの意思を、……伝達するための、……プロセスなのだと。@line_start|serious, determined\n"
    "B|……はっ、はぁ……っ！……今、……同期（シンクロ）……したわ……！@line_start, excited|rate=1.25|gap=0.10"
    "|direction=荒い呼吸で\n"
    "::SOURCE_END|D4.2"
)
# ai_job_abc3990d8fe6 dialogue-04.txt: three records joined by a literal backslash-n on one row.
ESCAPED_ROWS = (
    "::D2.1|\n"
    "A|……あの、悠希さん。その、紋様ですが、……脈動しているかのように……。,serious@line_start"
    "\\nB|脈動……？　それは、エネルギーの流動、あるいは……。,curious@line_start"
    "\\nB|……データとして、記録しておかなければ。,serious, composed narrative tone@line_start\n"
    "::D2.1_END|"
)

# ai_job_455db9ae3fc6 plan-attempt-1.txt (trimmed): the empty "ENDING|" continued into every "CHAPTER|" row.
PLAN_5MIN = (
    "TITLE|時を越えた再会、静寂の対話\n"
    "STORY|再会を果たした二人が、それぞれの歩みと互いへの想いを再確認する。\n"
    "ENDING|\n"
    "CHAPTER|1|再会の余韻と静かなる問い\n"
    "OBJECTIVE|再会直後の緊張を解き、互いの近況を共有する。\n"
    "OPENING|結界の中の社で、二人が静かに向かい合っている状態。\n"
    "SCENE|再会の挨拶と、現代の生活への適応について語り合う|二人が言葉を交わし始める|互いの健勝を確認した状態。\n"
    "CLOSING|互いの存在が孤独を癒やしていることを実感する。\n"
    "CHAPTER|2|記憶の断片と未来への誓い\n"
    "OBJECTIVE|過去の思い出を振り返り、互いへの信頼を確信に変える。\n"
    "SCENE|かつての封印の記憶を語る|昔の記憶の断片を辿り始める|現在の絆に意識が向いた状態。\n"
    "CLOSING|二人の間に揺るぎない信頼が結ばれる。\n"
    "CAST_CONTEXT|A|封印の巫女|穏やかで慈愛に満ちた、芯の強い女性。\n"
    "B|考古科学者|理知的でストイックな研究者。"
)
# ai_job_abc3990d8fe6 plan-attempt-1.txt (trimmed): full-width bars in SCENE and cast rows without a role.
PLAN_30MIN = (
    "TITLE|時を繋ぐ再会、記憶の断片\n"
    "ENDING|\n"
    "CHAPTER|1|再会の調べ\n"
    "OBJECTIVE|再会による互いの生存確認と、現在の状況の共有\n"
    "SCENE|二人が再会の挨拶を交わし、お茶を飲む｜再会への緊張と喜び｜互いの無事を確認し安堵する\n"
    "CHAPTER|2|止まった時間と動く時間\n"
    "SCENE|ことはが現代の風景や音に対する戸惑いを吐露する｜時間の感覚のズレの露呈｜現代への適応の難しさを自覚する\n"
    "CAST_CONTEXT|A|封印の巫女として、悠希と共に世界の行く末を見守り、支え続ける女性。\n"
    "B|考古科学者として、ことはの力を導き、人類の未来を切り拓こうとする女性。"
)


def _rows(raw: str) -> list[tuple[str, str | None, str | None]]:
    return [(line["text"], (line.get("integrated_direction") or {}).get("tags"),
             (line.get("integrated_direction") or {}).get("direction")) for line in legacy_lines(raw)]


class GluedRecordTests(unittest.TestCase):
    def test_a_comma_record_before_the_fields_becomes_the_tags(self) -> None:
        self.assertEqual(_rows(COMMA_RECORD), [
            ("はい、お待ちくださいね。……少し、お湯が沸くのを待ちましょうか。", "calm@line_start", "穏やかに"),
            ("変わったこと……？　それは、気になるわね。何か、新しい力でも現れたの？", "curious@line_start",
             "興味津々に身を乗り出して")])

    def test_a_bare_anchor_is_dropped_and_the_written_tags_field_stays(self) -> None:
        self.assertEqual(_rows(BARE_MARK_WITH_TAGS), [
            ("……あ。……すみません、少し、言葉が過ぎました。", "shy@line_start", "少し照れたように")])

    def test_a_direction_of_palette_tags_only_becomes_the_tags(self) -> None:
        self.assertEqual(_rows(BARE_MARK_DIRECTION_TAGS), [
            ("……その文献、まだ手元にあります。……今から、一緒に見てもらえませんか？", "serious, hesitant", None),
            ("……分からない、とは言えません。……ですが、ただ座って待っているわけにはいきませんね。",
             "determined@line_end", None)])

    def test_records_without_the_tags_key_or_with_tags_after_the_anchor(self) -> None:
        self.assertEqual(_rows(UNKEYED_RECORDS), [
            ("……見て、この波形。……ただの変動じゃないわ。", "serious@line_start", "冷静に分析する"),
            ("……決めたわ。この共鳴が、私たちの意思を、……伝達するための、……プロセスなのだと。",
             "serious, determined@line_start", None),
            ("……はっ、はぁ……っ！……今、……同期（シンクロ）……したわ……！", "excited@line_start", "荒い呼吸で")])

    def test_rows_joined_by_a_literal_backslash_n_split_and_keep_a_tag_with_a_comma_in_its_name(self) -> None:
        self.assertEqual([(text[-6:], tags) for text, tags, _ in _rows(ESCAPED_ROWS)], [
            ("ように……。", "serious@line_start"), ("るいは……。", "curious@line_start"),
            ("かなければ。", "serious, composed narrative tone@line_start")])

    def test_the_line_start_record_becomes_the_base_and_no_mark_reaches_the_script(self) -> None:
        parsed, _ = _dialogue(_request(), "A|はい、お待ちくださいね。,calm@line_start|rate=1.05|gap=1.20|direction=穏やかに")
        raw = {**parsed, "lines": [{**line, "character_id": "cast-a"} for line in parsed["lines"]]}
        lines = normalize_draft_dialogue(raw, permitted={"cast-a", "cast-b"}, character_name_to_id={}, chapter_index=0)
        directed, _ = _perform(_request(), lines["lines"])
        self.assertEqual((directed[0]["baseDelivery"], directed[0]["text"]), (["calm"], "はい、お待ちくださいね。"))

    def test_spoken_text_is_never_taken(self) -> None:
        for text in ("了解、OK@了解", "ハンドルは@yuki_02です", "line_startって何？", "おはよう。"):
            with self.subTest(text=text):
                self.assertEqual(split_glued_tag_record(text), (text, None, False))
        # A spoken word that is not a palette tag stays when no comma separates it from the text.
        self.assertEqual(split_glued_tag_record("それでokcalm@line_start")[0], "それでokcalm")
        self.assertEqual(split_glued_tag_record("それでok, calm@line_start")[:2], ("それでok", "calm@line_start"))


class TemplatePlanTests(unittest.TestCase):
    def test_a_full_width_bar_in_text_is_not_a_separator(self) -> None:
        cases = {
            # ruby mark at the start of the first part, with half-width separators
            "SCENE|｜朔《さく》の夜に二人が会う|離れて立つ|目が合う": ("｜朔《さく》の夜に二人が会う", "離れて立つ", "目が合う"),
            # a bar inside text on a half-width line
            "SCENE|AとB｜二人の再会|社の前|笑い合う": ("AとB｜二人の再会", "社の前", "笑い合う"),
            # ruby on a full-width-only line
            "SCENE|｜朔《さく》の夜に会う｜離れて立つ｜目が合う": ("｜朔《さく》の夜に会う", "離れて立つ", "目が合う"),
        }
        for row, (purpose, start, end) in cases.items():
            with self.subTest(row=row):
                plan = plan_from_records(tuple(_legacy_plan_records(f"TITLE|題\nCHAPTER|1|章\n{row}", {})))
                self.assertEqual(plan["chapters"][0]["semantic_scenes"], [{"purpose": purpose, "start": start, "end": end}])

    def test_the_recorded_full_width_only_scene_still_splits(self) -> None:
        plan = plan_from_records(tuple(_legacy_plan_records(PLAN_30MIN, {})))
        self.assertEqual(plan["chapters"][0]["semantic_scenes"][0]["start"], "再会への緊張と喜び")

    def test_an_empty_ending_does_not_swallow_the_chapters_and_every_cast_row_is_read(self) -> None:
        plan = plan_from_records(tuple(_legacy_plan_records(PLAN_5MIN, {"A": "ことは", "B": "御上悠希"})))
        self.assertEqual([chapter["title"] for chapter in plan["chapters"]],
                         ["再会の余韻と静かなる問い", "記憶の断片と未来への誓い"])
        self.assertEqual(plan["chapters"][0]["semantic_scenes"][0], {
            "purpose": "再会の挨拶と、現代の生活への適応について語り合う", "start": "二人が言葉を交わし始める",
            "end": "互いの健勝を確認した状態。"})
        self.assertEqual(plan["cast_contexts"]["B"], {"role": "考古科学者", "description": "理知的でストイックな研究者。"})
        self.assertFalse(plan.get("ending_quotes"))

    def test_full_width_scene_bars_and_cast_rows_without_a_role(self) -> None:
        plan = plan_from_records(tuple(_legacy_plan_records(PLAN_30MIN, {"A": "ことは", "B": "御上悠希"})))
        self.assertEqual(len(plan["chapters"]), 2)
        self.assertEqual(plan["chapters"][1]["semantic_scenes"][0], {
            "purpose": "ことはが現代の風景や音に対する戸惑いを吐露する", "start": "時間の感覚のズレの露呈",
            "end": "現代への適応の難しさを自覚する"})
        self.assertEqual(set(plan["cast_contexts"]), {"A", "B"})
        self.assertTrue(plan["cast_contexts"]["A"]["description"].startswith("封印の巫女として"))


if __name__ == "__main__":
    unittest.main()
