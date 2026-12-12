from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from typing import Any
from unittest.mock import patch

from server.app import app as _app  # noqa: F401
from server.modules.script_assistant_cast_composition import restore_cast_composition_emojis, restore_paraphrase_emojis
from server.modules.script_assistant_jobs import apply_script_assistant_proposal
from server.modules.script_assistant_models import ScriptAssistantApplyRequest
from server.modules.script_assistant_placeholders import strip_stray_placeholders
from test_script_assistant_v5 import V5Case, line, project, request, rows_of, run

LEAK = ("[EMOJI_", "[MARK_", "EMOJI_", "MARK_")
EMOJI_JOB = {"expression_control": "emoji", "tag_expressions": False, "cast_settings": {}}


def stored_text(job: dict[str, Any], source: dict[str, Any]) -> str:
    saved: dict[str, Any] = {}
    with (
        patch("server.modules.project_repository.read_project", return_value=project(source)),
        patch("server.modules.project_repository.write_project", side_effect=lambda p: saved.update(project=p)),
    ):
        apply_script_assistant_proposal(ScriptAssistantApplyRequest(
            proposal_id=job["proposalId"], source_signature=job["sourceSignature"], accepted_row_ids=[rows_of(job)[0]["id"]],
        ))
    return saved["project"]["scenes"][0]["lines"][0]["text"]


class ParaphraseRestoreTests(unittest.TestCase):
    SOURCE = "🐢ためらって😊ね"

    def test_a_surviving_placeholder_gets_its_emoji_back(self) -> None:
        self.assertEqual(restore_paraphrase_emojis("[EMOJI_1]迷いながら[EMOJI_2]ね", self.SOURCE), "🐢迷いながら😊ね")

    def test_a_dropped_placeholder_drops_its_emoji_and_invents_nothing(self) -> None:
        self.assertEqual(restore_paraphrase_emojis("迷いながら[EMOJI_2]ね", self.SOURCE), "迷いながら😊ね")
        self.assertEqual(restore_paraphrase_emojis("迷いながらね", self.SOURCE), "迷いながらね")

    def test_unknown_placeholders_are_stripped(self) -> None:
        self.assertEqual(restore_paraphrase_emojis("[EMOJI_9]迷って[EMOJI_0][MARK_1]ね", self.SOURCE), "迷ってね")

    def test_a_duplicated_placeholder_restores_once(self) -> None:
        self.assertEqual(restore_paraphrase_emojis("[EMOJI_1]迷って[EMOJI_1]ね", self.SOURCE), "🐢迷ってね")

    def test_a_moved_placeholder_moves_its_emoji(self) -> None:
        self.assertEqual(restore_paraphrase_emojis("迷って[EMOJI_2]ね[EMOJI_1]", self.SOURCE), "迷って😊ね🐢")

    def test_loose_spellings_are_placeholders_too(self) -> None:
        self.assertEqual(restore_paraphrase_emojis("［ＥＭＯＪＩ＿１］迷ってemoji 2ね", self.SOURCE), "🐢迷って😊ね")

    def test_a_line_without_emoji_only_loses_placeholders(self) -> None:
        self.assertEqual(restore_paraphrase_emojis("[EMOJI_1]迷ってね", "ためらってね"), "迷ってね")

    def test_the_authors_own_word_stays(self) -> None:
        self.assertEqual(restore_paraphrase_emojis("my emoji 1 だね", "my emoji 1 だね🐢"), "my emoji 1 だね")


class ComposeEmojiRestoreTests(unittest.TestCase):
    def test_extra_duplicate_and_loose_placeholders_never_remain(self) -> None:
        for answer in ("[EMOJI_1][EMOJI_1]僕です", "[EMOJI_7]僕です[EMOJI_1]", "［ＥＭＯＪＩ＿１］僕です", "僕です[MARK_1]"):
            with self.subTest(answer=answer):
                text = restore_cast_composition_emojis(answer, "😊私です")
                self.assertEqual(text.count("😊"), 1)
                self.assertFalse(any(token in text for token in LEAK), text)


class JobPlaceholderTests(V5Case):
    def run_paraphrase(self, answer: str, **extra: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        source = line("target", "a", "🐢前の台詞です。")
        job, calls = run(request("paraphrase", **extra), answer, source)
        self.assertEqual(calls[0]["user"]["original_target_rows"][0]["text"], "[EMOJI_1]前の台詞です。")
        return job, source

    def test_a_paraphrase_proposal_and_the_stored_line_never_hold_a_placeholder(self) -> None:
        for label, extra in (("tags", {}), ("emoji", EMOJI_JOB)):
            for answer, expected in (
                ("R1|A|[EMOJI_1]言い換えです。", "🐢言い換えです。"), ("R1|A|言い換えです。", "言い換えです。"),
                ("R1|A|[EMOJI_2][EMOJI_1]言い換え[EMOJI_1]です。", "🐢言い換えです。"), ("R1|A|[MARK_1]言い換えです。", "言い換えです。"),
            ):
                with self.subTest(job=label, answer=answer):
                    job, source = self.run_paraphrase(answer, **extra)
                    self.assertEqual(rows_of(job)[0]["text"], expected)
                    self.assertEqual(stored_text(job, source), expected)

    def test_a_paraphrase_of_only_a_placeholder_is_dropped(self) -> None:
        job, _ = self.run_paraphrase("R1|A|[EMOJI_1]")
        self.assertEqual(job["status"], "failed")

    def test_a_compose_row_of_a_tags_job_loses_a_foreign_placeholder(self) -> None:
        req = request("cast-compose", character_ids=["a"])
        job, _ = run(req, "R1|A|[MARK_1][EMOJI_1]僕はだめです", line("target", "a", "[calm]私はだめです"))
        self.assertEqual(rows_of(job)[0]["text"], "[calm]僕はだめです")

    def test_an_inserted_row_never_holds_a_bracketed_placeholder(self) -> None:
        job, _ = run(request("insert"), "A|[EMOJI_1]おはよう。[MARK_2]||tags=NONE")
        self.assertEqual(rows_of(job)[0]["text"], "おはよう。")


class CollisionTests(V5Case):
    SOURCE = "[EMOJI_1]メモ🐢です"

    def test_an_own_placeholder_literal_leaves_the_line_unchanged(self) -> None:
        self.assertIsNone(restore_paraphrase_emojis("[EMOJI_1]メモ[EMOJI_1]です", self.SOURCE))
        self.assertIsNone(restore_cast_composition_emojis("[EMOJI_1]メモ[EMOJI_1]です", self.SOURCE))
        self.assertEqual(restore_paraphrase_emojis("[EMOJI_5]メモです", "[EMOJI_5]メモです"), "[EMOJI_5]メモです")  # out of range: the author's word

    def test_no_proposal_is_made_for_such_a_line_but_its_siblings_stay(self) -> None:
        for label, extra in (("emoji", EMOJI_JOB), ("tags", {})):
            with self.subTest(job=label):
                job, _ = run(
                    request("paraphrase", line_ids=["x", "y"], **extra), "R1|A|[EMOJI_1]メモ[EMOJI_1]です\nR2|A|[EMOJI_1]言い換えです。",
                    line("x", "a", self.SOURCE), line("y", "a", "🐢前の台詞です。"),
                )
                self.assertEqual([row["text"] for row in rows_of(job)], ["🐢言い換えです。"])

    def test_cast_compose_of_an_emoji_job_keeps_such_a_line(self) -> None:
        job, _ = run(request("cast-compose", character_ids=["a"], **EMOJI_JOB), "R1|A|[EMOJI_1]メモ[EMOJI_1]です", line("target", "a", self.SOURCE))
        self.assertEqual(job["status"], "failed")  # nothing usable: the line stays as it is


class EmojiFieldTests(V5Case):
    ON = {**EMOJI_JOB, "cast_settings": {"a": {"emoji_expressions": True}, "b": {"emoji_expressions": True}}}

    def paraphrase(self, answer: str) -> str:
        job, _ = run(request("paraphrase", **self.ON), answer, line("target", "a", "🐢前の台詞です。"))
        return rows_of(job)[0]["text"]

    def test_placeholders_are_restored_first_then_the_emoji_field_applies(self) -> None:
        self.assertEqual(self.paraphrase("R1|A|[EMOJI_1]言い換えです。||emoji=🐢@言い換え"), "🐢言い換えです。")
        self.assertEqual(self.paraphrase("R1|A|[EMOJI_1]言い換えです。||emoji=🐢@言い換え;😊@です"), "🐢言い換え😊です。")
        self.assertEqual(self.paraphrase("R1|A|[EMOJI_1]言い換えです。||emoji=😊@言い換え"), "🐢😊言い換えです。")


class StrayPlaceholderTests(unittest.TestCase):
    def test_every_bracketed_placeholder_goes_unless_the_author_wrote_it(self) -> None:
        self.assertEqual(strip_stray_placeholders("a[EMOJI_1]b[MARK_22]c"), "abc")
        self.assertEqual(strip_stray_placeholders("a[EMOJI_1]b", "メモ[EMOJI_1]"), "a[EMOJI_1]b")

    def test_only_bracketed_forms_go_and_spacing_is_kept(self) -> None:
        self.assertEqual(strip_stray_placeholders(" a［ＭＡＲＫ＿２］b [emoji 3] "), " ab  ")
        self.assertEqual(strip_stray_placeholders("EMOJI 3だよ", "Emoji_3です"), "EMOJI 3だよ")
        self.assertEqual(strip_stray_placeholders("[EMOJI_3]だよ", "［ＥＭＯＪＩ＿３］です"), "[EMOJI_3]だよ")

    def test_ordinary_words_survive_in_an_inserted_row(self) -> None:
        for body in ("Mark 2を見て", "Mark2号機", "MARK-1です", "絵文字はemoji 3つまで", " 余白を残す "):
            for extra, field in (({}, "tags=NONE"), (EMOJI_JOB, "emoji=NONE")):
                with self.subTest(body=body, job=field):
                    job, _ = run(request("insert", **extra), f"A|{body}||{field}")
                    self.assertEqual(rows_of(job)[0]["text"], body.strip())

    def test_bracketed_strays_are_removed_from_an_inserted_row(self) -> None:
        job, _ = run(request("insert"), "A|おはよう。[EMOJI_1]［ｍａｒｋ＿2］ね||tags=NONE")
        self.assertEqual(rows_of(job)[0]["text"], "おはよう。ね")
        job, _ = run(request("rewrite"), "A|EMOJI 3だよ||tags=NONE", line("target", "a", "EMOJI 3です"))
        self.assertEqual(rows_of(job)[0]["text"], "EMOJI 3だよ")


if __name__ == "__main__":
    unittest.main()
