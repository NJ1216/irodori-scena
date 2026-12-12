"""Draft output of Gemma 4 26B-A4B on llama.cpp (OpenAI-compatible card), recorded on DEV 2026-12-11.

Recorded jobs: ai_job_63c17cf1463e (5 min) and ai_job_51d65f71a7ec (30 min). Each shape below is copied from the
model's raw answer (lines trimmed). Leaked field values and a tag placed inside a word are removed deterministically and
the spoken words stay verbatim; a long run of one short unit inside a line is collapsed to one unit; a source marker
written in a variant spelling still opens or closes its source.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from typing import Any
from unittest.mock import patch

from server.app import AiDirectionRequest
from server.modules.direction_fields import split_direction_payload
from server.modules.draft_dialogue import _schema_dialogue
from server.modules.draft_scoped_protocol import parse_scoped_dialogue
from server.modules.draft_tag_lines import finish_tag_lines
from server.modules.llm_degeneration import (
    REPEAT_RUN_LIMIT, StreamDegenerationStop, collapse_repeated_runs, degeneration_cut, stop_on_degeneration,
)
from server.modules.llm_tag_policy import apply_tag_records, parse_tag_records
from server.modules.ollama_native import ollama_native_stream_result
from server.registry import deps

# ai_job_63c17cf1463e dialogue-05.txt: "||tags=NONE|base=X" came out as ",X" right before "|rate=".
RECORDED_COMMA_BASE = (
    "::D2.2|\n"
    "NORMAL|A|……ええ。……でも、その道のりは、決して孤独なものではありませんよ。,gentle|rate=1.00|gap=1.20|direction=微笑んで\n"
    "NORMAL|A|……はい。……共に、行きましょう。……新しい、夜明けを、迎えるために。,wistful, relieved|rate=0.95|gap=2.00"
    "|direction=静かに、しかし力強く\n"
    "::SOURCE_END|"
)
# ai_job_51d65f71a7ec dialogue-11.txt: the field separator written as a literal backslash-n.
RECORDED_ESCAPED_NEWLINE = (
    "::SOURCE|D4.2\n"
    "B|……もし、私の、理論が、誤っていたら……。……その時こそ、本当の、絶望が、始まるのですね……。\\ntags=worried"
    "|base=worried|rate=1.05|gap=1.20|direction=不安を抱えながらも、自分に言い聞かせるように\n"
    "B|……はい……。……共に……。||tags=NONE|base=calm|rate=1.00|gap=0.50|direction=静かに、しかし力強く\n"
    "::SOURCE_END|D4.2"
)
DOTS = "……。"


def legacy_lines(raw: str) -> list[dict[str, Any]]:
    """The tags-job legacy path of the dialogue contract: scoped parse, records, schema lines, tag-line cleaning."""
    parsed = parse_scoped_dialogue(raw, allowed_speakers={"A", "B"}, speaker_aliases={"A": "A", "B": "B"},
                                   expression_control="tags")
    records = tuple({"speaker": line["character_id"], "text": line["text"], **(line.get("integrated_direction") or {}),
                     "source": line.get("development_id") or "D1.1", "source_complete": line.get("source_complete", False)}
                    for line in parsed["lines"])
    result = _schema_dialogue(records, tags=True)
    result.update({"_contract_mode": "legacy", "_partial": False})
    finish_tag_lines(result, raw, "tags")
    return result["lines"]


class LeakedFieldTests(unittest.TestCase):
    def test_a_base_value_written_after_a_comma_leaves_the_text_and_becomes_the_base(self) -> None:
        lines = legacy_lines(RECORDED_COMMA_BASE)
        self.assertEqual([line["text"] for line in lines], [
            "……ええ。……でも、その道のりは、決して孤独なものではありませんよ。",
            "……はい。……共に、行きましょう。……新しい、夜明けを、迎えるために。",
        ])
        self.assertEqual([line["integrated_direction"]["base"] for line in lines], ["gentle", "wistful, relieved"])
        self.assertEqual(lines[0]["integrated_direction"]["rate"], "1.00")
        self.assertEqual(lines[0]["integrated_direction_source_text"], lines[0]["text"])

    def test_a_written_base_field_is_kept_and_the_comma_tail_still_leaves_the_text(self) -> None:
        raw = "::SOURCE|D1.1\nA|ありがとう。,gentle|base=calm|rate=1.00\n::SOURCE_END|D1.1"
        line = legacy_lines(raw)[0]
        self.assertEqual(line["text"], "ありがとう。")
        self.assertEqual(line["integrated_direction"]["base"], "calm")

    def test_a_comma_tail_that_is_not_a_delivery_tag_stays_spoken_text(self) -> None:
        for text in ("ええ、OK,thanks", "数字は1,200です", "Hello,world", "そうね,gentlemen"):
            with self.subTest(text=text):
                raw = f"::SOURCE|D1.1\nA|{text}||rate=1.00\n::SOURCE_END|D1.1"
                self.assertEqual(legacy_lines(raw)[0]["text"], text)

    def test_an_escaped_newline_before_a_field_name_separates_the_fields(self) -> None:
        lines = legacy_lines(RECORDED_ESCAPED_NEWLINE)
        self.assertEqual([line["text"] for line in lines], [
            "……もし、私の、理論が、誤っていたら……。……その時こそ、本当の、絶望が、始まるのですね……。",
            "……はい……。……共に……。",
        ])
        self.assertEqual(lines[0]["integrated_direction"]["tags"], "worried")
        self.assertEqual(lines[0]["integrated_direction"]["base"], "worried")
        self.assertEqual(lines[1]["integrated_direction"]["base"], "calm")  # the well-formed sibling is unchanged

    def test_an_escaped_newline_inside_spoken_text_is_not_a_separator(self) -> None:
        for tags in (True, False):
            with self.subTest(tags=tags):
                self.assertEqual(split_direction_payload("改行は\\nで書く。", tags=tags), ("改行は\\nで書く。", None))
                self.assertEqual(split_direction_payload("台詞。\\nrate=1.10", tags=tags), ("台詞。", "rate=1.10"))


class AnchorInsideWordTests(unittest.TestCase):
    def test_the_recorded_anchor_inside_a_kanji_word_tags_the_whole_word(self) -> None:
        # ai_job_63c17cf1463e dialogue-01.txt: tags=wistful@風 on 夜風が、… gave 夜[wistful]風.
        self.assertEqual(apply_tag_records("夜風が、とても心地よいです。", parse_tag_records("wistful@風")),
                         "[wistful]夜風が、とても心地よいです。")

    def test_a_katakana_or_latin_word_is_not_split_either(self) -> None:
        self.assertEqual(apply_tag_records("あのスマートフォンね。", parse_tag_records("shy@フォン")), "あの[shy]スマートフォンね。")
        self.assertEqual(apply_tag_records("それはiPhoneです。", parse_tag_records("shy@Phone")), "それは[shy]iPhoneです。")

    def test_anchors_at_a_word_start_stay_where_they_are(self) -> None:
        cases = {
            ("これが、現代の、白桃……なのですね。", "delighted@白桃"): "これが、現代の、[delighted]白桃……なのですね。",
            ("こうして、隣にあなたがいてくれるだけで……。", "shy@隣にあなたがい"): "こうして、[shy]隣にあなたがいてくれるだけで……。",
            ("何よりの贈り物です。", "delighted, bright@贈り物"): "何よりの[delighted, bright]贈り物です。",
            ("今日は本当にありがとう。", "delighted@本当"): "今日は[delighted]本当にありがとう。",
            ("明日東京へ行く。", "excited@東京"): "明日[excited]東京へ行く。",
            ("大学生活が楽しい。", "shy@生活"): "大学[shy]生活が楽しい。",
        }
        for (source, proposal), expected in cases.items():
            with self.subTest(proposal=proposal):
                self.assertEqual(apply_tag_records(source, parse_tag_records(proposal)), expected)


class RepeatedRunTests(unittest.TestCase):
    def test_the_recorded_runs_collapse_to_one_unit_and_keep_the_prefix(self) -> None:
        # ai_job_51d65f71a7ec dialogue-06, -09 and -18: up to 2,143 characters of ……。 in one line.
        self.assertEqual(collapse_repeated_runs("……ふふ。" + DOTS * 700 + "……"), "……ふふ。……")  # cut at the token limit
        self.assertEqual(collapse_repeated_runs("……ふふ。" + DOTS * 700), "……ふふ。……。")
        self.assertEqual(collapse_repeated_runs("まるで……。" + DOTS * 800), "まるで……。")
        self.assertEqual(collapse_repeated_runs(DOTS * 810), DOTS)

    def test_dramatic_silence_and_short_repeats_are_valid_text(self) -> None:
        for text in (DOTS, DOTS * 3, "……。……。……。……ふふ。", "あああああ！", "ーー" * 20, "はは" * 30):
            with self.subTest(text=text[:12]):
                self.assertEqual(collapse_repeated_runs(text), text)

    def test_the_threshold_is_the_stream_stop_threshold(self) -> None:
        under = "前" + "ー" * (REPEAT_RUN_LIMIT - 1) + "後"
        self.assertEqual(collapse_repeated_runs(under), under)
        self.assertEqual(collapse_repeated_runs("前" + "ー" * REPEAT_RUN_LIMIT + "後"), "前ー後")
        self.assertEqual(collapse_repeated_runs("前" + "あいうえ" * 40 + "後"), "前あいうえ後")
        self.assertEqual(collapse_repeated_runs("前" + "あいうえお" * 40), "前" + "あいうえお" * 40)  # 5 is not short

    def test_a_long_run_in_one_line_is_collapsed_in_the_draft_line_and_its_siblings_stay(self) -> None:
        raw = ("::SOURCE|D1.1\nNORMAL|B|まるで" + DOTS * 300 + "||rate=1.00\n"
               "NORMAL|A|" + DOTS + "||rate=0.90\n::SOURCE_END|D1.1")
        lines = legacy_lines(raw)
        self.assertEqual([line["text"] for line in lines], ["まるで" + DOTS, DOTS])
        self.assertEqual(lines[0]["integrated_direction_source_text"], "まるで" + DOTS)

    def test_the_stream_stop_keeps_one_unit_of_the_repeated_run(self) -> None:
        content = "NORMAL|B|" + DOTS * 60
        self.assertEqual(degeneration_cut(content), len("NORMAL|B|"))  # where the run begins is unchanged
        with self.assertRaises(StreamDegenerationStop) as stopped:
            stop_on_degeneration(content)
        self.assertEqual(stopped.exception.content, "NORMAL|B|" + DOTS)

    def test_a_legacy_text_stream_honours_the_contract_degeneration_stop(self) -> None:
        text = "A|まるで" + DOTS * 400
        seen: list[int] = []

        def stream(request: Any, *, on_progress=None, **_: Any) -> str:
            for end in range(40, len(text) + 40, 40):
                seen.append(end)
                on_progress(text[:end])
            return text

        contract = deps.LlmRecordContract("draft-dialogue", 2, {}, "speaker", legacy_parser=lambda content: [
            {"speaker": "A", "text": content.partition("|")[2]}], stream_stop=stop_on_degeneration)
        request = AiDirectionRequest(base_url="http://127.0.0.1:9999/v1", model="m", provider="openai", line_ids=["a"])
        with patch("server.modules.llm_client.openai_stream_text_completion", stream), \
                patch("server.modules.llm_completion_service._schema_enabled", return_value=False):
            result = deps.complete_records(request, contract=contract, system="s", user={}, max_tokens=64, stream=True)
        self.assertEqual(result.mode, "legacy")
        self.assertLess(len(seen), len(text) // 40)  # stopped early instead of reading to the token limit
        self.assertIn("degeneration_stop", result.transport.warnings)
        self.assertTrue(result.transport.partial)
        kept = result.records[0]["text"]  # the prefix and one period of the run, as the stream happened to end
        self.assertTrue(kept.startswith("まるで" + DOTS), kept)
        self.assertLessEqual(len(kept), len("まるで") + 2 * len(DOTS))


    def test_an_ollama_text_stream_stop_keeps_the_text_in_the_usage_ledger(self) -> None:
        text = "A|まるで" + DOTS * 400
        recorded: list[str] = []

        def native(request: Any, *, on_progress=None, **_: Any) -> tuple[str, None]:
            for end in range(40, len(text) + 40, 40):
                on_progress(text[:end])
            return text, None

        class Scope:
            def __init__(self, *_: Any, **__: Any) -> None:
                self.output_text, self.total = "", None

            def __enter__(self) -> "Scope":
                return self

            def __exit__(self, *exc: Any) -> None:
                recorded.append(self.output_text)

        request = AiDirectionRequest(base_url="http://127.0.0.1:11434/v1", model="m", provider="ollama", line_ids=["a"])
        with patch("server.modules.ollama_native.ollama_native_completion", native), \
                patch("server.modules.ollama_native.llm_usage_scope", Scope), \
                self.assertRaises(StreamDegenerationStop) as stopped:
            ollama_native_stream_result(request, system="s", user={}, max_tokens=64, debug_response_path=None,
                                        on_progress=stop_on_degeneration, loop_detector=None, should_cancel=None,
                                        job_id=None, sampling={})
        self.assertEqual(recorded, [stopped.exception.content])
        self.assertTrue(recorded[0].startswith("A|まるで" + DOTS))


class SourceMarkerVariantTests(unittest.TestCase):
    def parse(self, raw: str) -> list[dict[str, Any]]:
        return parse_scoped_dialogue(raw, allowed_speakers={"A", "B"}, speaker_aliases={"A": "A", "B": "B"},
                                     expression_control="tags")["lines"]

    def test_the_recorded_bare_source_and_empty_end_marker_complete_the_source(self) -> None:
        lines = self.parse(RECORDED_COMMA_BASE)
        self.assertEqual({(line["development_id"], line.get("source_complete")) for line in lines}, {("D2.2", True)})

    def test_a_bare_end_marker_with_its_id_completes_the_source(self) -> None:
        # ai_job_63c17cf1463e dialogue-02.txt: ::D1.2| ... ::D1.2_END|
        lines = self.parse("::D1.2|\nNORMAL|B|本当に、そうですね。||rate=1.00\n::D1.2_END|")
        self.assertEqual((lines[0]["development_id"], lines[0].get("source_complete")), ("D1.2", True))

    def test_an_end_marker_of_another_source_or_with_no_source_open_completes_nothing(self) -> None:
        lines = self.parse("::D1.2|\nA|ねえ。||rate=1.00\n::D2.2_END|\nA|うん。||rate=1.00\n::SOURCE_END|")
        self.assertEqual([(line.get("development_id"), line.get("source_complete")) for line in lines],
                         [("D1.2", None), (None, None)])
        self.assertEqual(self.parse("::SOURCE|D1.1\nA|はい。\n::SOURCE_END|D1.1")[0].get("source_complete"), True)
        self.assertEqual(self.parse("::A\nTEXT: やあ。\n::END")[0]["text"], "やあ。")  # a bare speaker header is no source


if __name__ == "__main__":
    unittest.main()
