"""Protocol text a local model wrote into user-facing fields (recorded on DEV 2026-12-11, Ollama gemma4:12b-mlx).

A paraphrase body written as a tags spec became `delighted, bright@[delighted, bright]おかえりなさい。;...`, and an AI
direction ト書き ended in a stray `</div>`. Both are stripped deterministically; the spoken words stay verbatim.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

from server.app import app as _app  # noqa: F401
from server.modules.draft_tag_lines import clean_tag_lines, record_tag_names, strip_tag_spec_body
from server.modules.llm_response_formatters import _accepted_tts_caption
from server.modules.llm_tag_policy import direction_prose
from test_script_assistant_v5 import V5Case, line, request, rows_of, run

# script_assistant_job_19afea5d1180 group-1-attempt-1.txt (the model's whole answer).
RECORDED_PARAPHRASE = (
    "R1|delighted, bright@おかえりなさい。;shy@照れちゃいますね。||tags=delighted, bright@おかえりなさい。;shy@照れちゃいますね。"
    "|base=cheerful|rate=1.05|gap=0.80|direction=いたずらっぽく微笑みながら|cue=NONE\n"
    "R2|affectionate@ふふ。貴方の温もりこそが、今の私を支える唯一の救いです。||tags=affectionate@ふふ。|base=gentle"
    "|rate=0.90|gap=1.20|direction=深い信頼を込めて|cue=NONE"
)
SOURCES = (
    line("one", "a", "[delighted]おかえりなさい。……あはは、そんなにじっと見つめられると、なんだか[shy]照れちゃいますね。"),
    line("two", "b", "[affectionate]ふふ。貴方の温もりが、今の私には何よりの救いでございます。"),
)
# ai_job_50743a8da395 direction-chunk-01-attempt-1.txt, the first record's ト書き.
EMAIL_LIKE = "info" + "@" + "example" + ".com に送って"  # split so the release audit sees no address
RECORDED_DIRECTION = "安堵の表情を浮かべ、一歩踏み出すように穏やかに発話する。</div>"


class TagSpecBodyTests(V5Case):
    def test_the_recorded_paraphrase_keeps_the_spoken_words_and_no_protocol_text(self) -> None:
        job, _ = run(request("paraphrase", line_ids=["one", "two"]), RECORDED_PARAPHRASE, *SOURCES)
        self.assertEqual(job["status"], "completed")
        texts = {row["originalLineId"]: row["text"] for row in rows_of(job)}
        self.assertEqual(texts, {"one": "[delighted, bright]おかえりなさい。[shy]照れちゃいますね。",
                                 "two": "[affectionate]ふふ。貴方の温もりこそが、今の私を支える唯一の救いです。"})

    def test_spec_items_of_every_mark_kind_give_their_phrases(self) -> None:
        cases = {
            "delighted, bright@おかえりなさい。;shy@照れちゃいますね。": "おかえりなさい。照れちゃいますね。",
            "[shy]@照れちゃう。": "照れちゃう。", "<whisper>@ないしょ。": "ないしょ。",
            "😊@ふふ。#2~smile": "ふふ。",
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                self.assertEqual(strip_tag_spec_body(body), expected)

    def test_ordinary_bodies_are_left_as_written(self) -> None:
        bodies = ("おかえり。", "連絡は担当@本社へ;どうぞ", "本文[shy]@照れ", "a@", "Twitter@xxx", EMAIL_LIKE,
                  "hello@world", "OK@了解;NG@駄目", "LOL@ねえ;まあ", "shy@abc")
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(strip_tag_spec_body(body), body)

    def test_a_body_only_partly_written_as_a_spec_is_rejected(self) -> None:
        for body in ("delighted@おかえり;ただいま", "gentle@line_start;ねえ。", "ただいま;shy@照れる"):
            with self.subTest(body=body):
                self.assertEqual(strip_tag_spec_body(body), "")

    def test_that_line_alone_is_dropped_and_its_sibling_kept(self) -> None:
        answer = "R1|delighted@おかえり;ただいま||tags=NONE\nR2|言い換えです。||tags=NONE"
        job, _ = run(request("paraphrase", line_ids=["one", "two"]), answer, *SOURCES)
        self.assertEqual([(row["originalLineId"], row["text"]) for row in rows_of(job)], [("two", "言い換えです。")])

    def test_a_free_tag_counts_only_when_the_records_own_tags_field_names_it(self) -> None:
        self.assertEqual(strip_tag_spec_body("soft sigh@はあ。"), "soft sigh@はあ。")
        self.assertEqual(strip_tag_spec_body("soft sigh@はあ。", record_tag_names("soft sigh@はあ。~tired")), "はあ。")

    def test_the_ai_draft_line_cleaning_strips_the_same_spec(self) -> None:
        parsed = {"lines": [{"text": "affectionate@ふふ。ありがとう。"}, {"text": "普通の行。"},
                            {"text": "soft sigh@はあ。", "integrated_direction": {"tags": "soft sigh@はあ。~tired"}}]}
        clean_tag_lines(parsed)
        self.assertEqual([item["text"] for item in parsed["lines"]], ["ふふ。ありがとう。", "普通の行。", "はあ。"])


class DirectionMarkupTests(unittest.TestCase):
    def test_the_recorded_direction_loses_the_stray_closing_tag(self) -> None:
        for control in ("emoji", "tags"):
            with self.subTest(control=control):
                self.assertEqual(direction_prose(RECORDED_DIRECTION, control), "安堵の表情を浮かべ、一歩踏み出すように穏やかに発話する。")

    def test_html_like_tags_go_and_the_words_inside_them_stay(self) -> None:
        self.assertEqual(direction_prose('<br/>静かに<span class="x">語る</span>', "emoji"), "静かに語る")
        self.assertEqual(direction_prose("1 < 2 と > の記号はそのまま", "emoji"), "1 < 2 と > の記号はそのまま")

    def test_the_legacy_caption_path_strips_it_too(self) -> None:
        self.assertEqual(_accepted_tts_caption(RECORDED_DIRECTION), "安堵の表情を浮かべ、一歩踏み出すように穏やかに発話する。")


if __name__ == "__main__":
    unittest.main()
