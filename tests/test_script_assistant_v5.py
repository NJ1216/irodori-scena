from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import re
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import app as _app  # noqa: F401
from server.modules.script_assistant_cast_composition import (
    mask_cast_composition_rows, restore_cast_composition_emojis,
)
from server.modules.script_assistant_jobs import (
    apply_script_assistant_proposal, public_script_assistant_job, run_script_assistant_job,
)
from server.modules.script_assistant_models import ScriptAssistantApplyRequest, ScriptAssistantRequest
from server.modules.runtime_state import DRAFT_LLM_THREAD_CONTEXT, SCRIPT_ASSISTANT_JOBS, SCRIPT_ASSISTANT_PROPOSALS

# "generation_candidate" is an existing cast-payload key, not the expression generation.
BAD_WORDS = re.compile(r"emoji|絵文字|v4|v5|世代|expression_?control|generation(?!_candidate)", re.IGNORECASE)
CAST_ON = {"a": {"tag_expressions": True}, "b": {"tag_expressions": True}}


def line(line_id: str, cast: str, text: str | None = None, **extra: Any) -> dict[str, Any]:
    return {"id": line_id, "characterId": cast, "text": text or line_id, "stageDirection": "",
            "takes": [], "selectedTakeId": None, **extra}


def project(*lines: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": "test", "characters": [
            {"id": "a", "name": "彩", "profile": "落ち着いている"},
            {"id": "b", "name": "蓮", "profile": "快活"},
        ],
        "settings": {"speechRate": 1.2, "lineGap": 0.7},
        "scenes": [{"id": "scene-1", "title": "一", "lines": list(lines)}],
    }


def request(operation: str = "rewrite", **extra: Any) -> ScriptAssistantRequest:
    fields: dict[str, Any] = {
        "operation": operation, "character_ids": ["a", "b"], "base_url": "http://127.0.0.1:9999/v1",
        "model": "test-model", "expression_control": "tags", "cast_settings": CAST_ON,  # the UI sends the per-cast switches only
    }
    if operation == "insert":
        fields.update(scene_id="scene-1", line_ids=[])
    else:
        fields.setdefault("line_ids", ["target"])
    fields.update(extra)
    return ScriptAssistantRequest(**fields)


def run(req: ScriptAssistantRequest, generated: str, *lines: dict[str, Any], cut: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    value = project(*(lines or (line("target", "a", "前の台詞です。"),)))
    job_id = "script_assistant_job_v5"
    SCRIPT_ASSISTANT_JOBS[job_id] = {"id": job_id, "status": "planning", "cancelRequested": False,
                                      "expressionControl": req.expression_control}
    calls: list[dict[str, Any]] = []

    def fake(_request: Any, _job_id: str, *, system: str, user: dict[str, Any], feature: str, **_kw: Any) -> str:
        calls.append({"system": user.get("task_instructions") or user.get("dialogue_instructions", system), "user": user, "feature": feature})
        DRAFT_LLM_THREAD_CONTEXT.finish_reason = "length" if cut else "stop"
        return "別の経路で会話を進める。" if feature == "script-assistant-rewrite-plan" else generated

    with (
        patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/script-assistant-v5-test")),
        patch("server.modules.script_assistant_jobs._call", side_effect=fake),
        patch("server.modules.script_assistant_fitting.context_limit", return_value=32768),
    ):
        run_script_assistant_job(job_id, req, value)
    return SCRIPT_ASSISTANT_JOBS[job_id], [item for item in calls if item["feature"] == "script-assistant-dialogue"]


def rows_of(job: dict[str, Any]) -> list[dict[str, Any]]:
    return job["groups"][0]["rows"]


class V5Case(unittest.TestCase):
    def setUp(self) -> None:
        SCRIPT_ASSISTANT_JOBS.clear()
        SCRIPT_ASSISTANT_PROPOSALS.clear()


class PromptTests(V5Case):
    def test_generating_operations_use_the_tags_record_and_no_emoji_words(self) -> None:
        for operation, extra in (("insert", {}), ("rewrite", {}), ("paraphrase", {})):
            with self.subTest(operation=operation):
                answer = "R1|A|言い換えです。" if operation == "paraphrase" else "A|おはよう。||tags=NONE"
                _, calls = run(request(operation, **extra), answer)
                text = calls[0]["system"] + json.dumps(calls[0]["user"], ensure_ascii=False)
                self.assertIsNone(BAD_WORDS.search(text), BAD_WORDS.search(text))
                self.assertIn("tags=calm@line_start", calls[0]["system"])  # a real tag, no base field (2026-12-11)
                self.assertIn("表情タグ演出ルール", calls[0]["system"])
                self.assertIn("rateは行全体の基本テンポ", calls[0]["system"])

    def test_cast_compose_prompt_uses_mark_placeholders_and_no_emoji_words(self) -> None:
        req = request("cast-compose", character_ids=["a"])
        _, calls = run(req, "R1|A|[MARK_1]言い直し。", line("target", "a", "[calm]前の台詞です。"))
        text = calls[0]["system"] + json.dumps(calls[0]["user"], ensure_ascii=False)
        self.assertIsNone(BAD_WORDS.search(text), BAD_WORDS.search(text))
        self.assertIn("MARK_", calls[0]["system"])
        self.assertEqual(calls[0]["user"]["original_target_rows"][0]["text"], "[MARK_1]前の台詞です。")

    def test_rulebook_follows_the_cast_switches_alone_but_pace_rules_stay(self) -> None:
        for extra in ({"cast_settings": {"a": {"tag_expressions": False}, "b": {}}},
                      {"cast_settings": {"a": {"tag_expressions": False}, "b": {}}, "tag_expressions": True}):
            with self.subTest(extra=extra):
                _, calls = run(request("insert", **extra), "A|おはよう。||tags=NONE")
                self.assertNotIn("表情タグ演出ルール", calls[0]["system"])
                self.assertIn("rateは行全体の基本テンポ", calls[0]["system"])
                self.assertIsNone(BAD_WORDS.search(calls[0]["system"] + json.dumps(calls[0]["user"], ensure_ascii=False)))

    def test_ui_shaped_request_with_the_cast_switch_on_gets_rules_and_tags(self) -> None:
        for operation, answer in (("insert", "A|おはよう。||tags=calm@line_start"), ("rewrite", "A|おはよう。||tags=calm@line_start"),
                                  ("paraphrase", "R1|A|おはよう。||tags=calm@line_start")):
            with self.subTest(operation=operation):
                req = request(operation)
                self.assertFalse(req.tag_expressions)
                job, calls = run(req, answer)
                self.assertIn("表情タグ演出ルール", calls[0]["system"])
                # The line-start delivery tag becomes the row's base (2026-12-11), not an inline chip.
                self.assertEqual((rows_of(job)[0]["text"], rows_of(job)[0].get("baseDelivery")), ("おはよう。", ["calm"]))

    def test_ui_shaped_cast_compose_keeps_author_markup(self) -> None:
        req = request("cast-compose", character_ids=["a"])
        self.assertFalse(req.tag_expressions)
        job, _ = run(req, "R1|A|[MARK_1]僕はだめです", line("target", "a", "[calm]私はだめです"))
        self.assertEqual(rows_of(job)[0]["text"], "[calm]僕はだめです")

    def test_cast_preferences_carry_the_tag_switch(self) -> None:
        req = request("insert", cast_settings={"a": {"tag_expressions": True}, "b": {"tag_expressions": False}})
        _, calls = run(req, "A|おはよう。||tags=NONE")
        prefs = {item["name"]: item["preferences"] for item in calls[0]["user"]["selected_casts"]}
        self.assertEqual(prefs["彩"]["tags"], "許可")
        self.assertEqual(prefs["蓮"]["tags"], "禁止")

    def test_v41_job_keeps_the_emoji_record(self) -> None:
        req = request("insert", expression_control="emoji", tag_expressions=False, cast_settings={})
        _, calls = run(req, "A|おはよう。||emoji=NONE")
        self.assertIn("emoji=NONE", calls[0]["system"])
        self.assertNotIn("tags=", calls[0]["system"])


class InsertTagTests(V5Case):
    def test_valid_records_apply_and_a_bad_sibling_is_dropped(self) -> None:
        generated = "A|おはよう、今日もいい天気だね。||tags=calm@line_start;[ささやき]@おはよう;<whisper>@いい天気|rate=1.1|gap=0.5|direction=静かに|cue=NONE"
        job, _ = run(request("insert"), generated)
        row = rows_of(job)[0]
        self.assertEqual(row["text"], "おはよう、今日も<whisper>いい天気</whisper>だね。")
        self.assertEqual(row["baseDelivery"], ["calm"])  # the line-start tag is the base (2026-12-11)
        self.assertEqual((row["speechRate"], row["gapSeconds"], row["stageDirection"]), (1.1, 0.5, "静かに"))
        self.assertEqual(row["freeTags"], [])
        self.assertEqual(job["freeTagCount"], 0)

    def test_free_tag_is_a_transient_proposal_with_its_reason(self) -> None:
        generated = "A|おはよう。||tags=soft chuckle@line_end~小さく笑う;calm@line_start|rate=1.0"
        job, _ = run(request("insert"), generated)
        row = rows_of(job)[0]
        self.assertEqual((row["text"], row["baseDelivery"]), ("おはよう。[soft chuckle]", ["calm"]))
        self.assertEqual(row["freeTags"], [{"tag": "soft chuckle", "reason": "小さく笑う"}])
        self.assertEqual(job["freeTagCount"], 1)
        self.assertEqual(public_script_assistant_job(job)["freeTagCount"], 1)
        self.assertNotIn("expressionControl", public_script_assistant_job(job))

    def test_off_cast_gets_no_tags_but_keeps_other_fields(self) -> None:
        req = request("insert", cast_settings={"a": {"tag_expressions": True}, "b": {"tag_expressions": False}})
        job, _ = run(req, "B|おはよう。||tags=soft chuckle@line_end~小さく笑う|rate=1.2|gap=0.4|direction=明るく")
        row = rows_of(job)[0]
        self.assertEqual(row["text"], "おはよう。")
        self.assertEqual((row["speechRate"], row["gapSeconds"]), (1.2, 0.4))
        self.assertEqual((row["freeTags"], job["freeTagCount"]), ([], 0))

    def test_leaked_markup_and_emoji_in_the_body_are_removed(self) -> None:
        job, _ = run(request("insert"), "A|[calm]おはよう😊<whisper>ね</whisper>。||tags=NONE")
        self.assertEqual(rows_of(job)[0]["text"], "おはようね。")

    def test_truncated_response_drops_only_the_cut_record(self) -> None:
        generated = "A|おはよう。||tags=calm@line_start;<whisper>@おは"
        job, _ = run(request("insert"), generated, cut=True)
        self.assertEqual((rows_of(job)[0]["text"], rows_of(job)[0]["baseDelivery"]), ("おはよう。", ["calm"]))

    def test_truncated_last_row_keeps_earlier_rows_and_other_cut_items_drop(self) -> None:
        generated = "A|おはよう。||tags=calm@line_start|rate=1.1\nB|こんにちは。||tags=soft chuckle@line_end~笑う|rate=1."
        job, _ = run(request("insert", target_line_count=2), generated, cut=True)
        first, second = rows_of(job)
        self.assertEqual((first["text"], first["baseDelivery"], first["speechRate"]), ("おはよう。", ["calm"], 1.1))
        self.assertEqual(second["text"], "こんにちは。[soft chuckle]")
        self.assertEqual(second["speechRate"], 1.2)  # the cut rate item is dropped; the request default stays
        job2, _ = run(request("insert"), "A|おはよう。||tags=calm@line_start;soft chuckle@line_end~笑", cut=True)
        self.assertEqual((rows_of(job2)[0]["text"], job2["freeTagCount"]), ("おはよう。", 0))

    def test_free_tag_count_covers_only_kept_lines(self) -> None:
        generated = (
            "A|おはよう。||tags=soft chuckle@line_end~笑う\n"
            "B|こんにちは。||tags=deep sigh@line_end~ため息"
        )
        job, _ = run(request("insert", target_line_count=1), generated)
        self.assertEqual(len(rows_of(job)), 1)
        self.assertEqual(job["freeTagCount"], 1)


class RewriteParaphraseTests(V5Case):
    def test_rewrite_applies_tags_per_row(self) -> None:
        job, calls = run(request("rewrite"), "A|えっ、本当に？||tags=surprised@line_start|rate=1.0")
        self.assertEqual((rows_of(job)[0]["text"], rows_of(job)[0]["baseDelivery"]), ("えっ、本当に？", ["surprised"]))
        self.assertIn("tags=calm@line_start", calls[0]["system"])

    def test_paraphrase_keeps_owner_and_applies_tags_to_the_new_text(self) -> None:
        generated = "R1|A|言い換えた台詞です。||tags=calm@line_start\nR1|A|二回目は無視される。||tags=shy@line_start"
        job, _ = run(request("paraphrase"), generated)
        rows = rows_of(job)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["text"], rows[0]["baseDelivery"]), ("言い換えた台詞です。", ["calm"]))
        self.assertEqual(rows[0]["originalLineId"], "target")


class CastComposeTests(V5Case):
    SOURCE = "[calm]私は<whisper>だめ</whisper>です😊"

    def compose(self, answer: str) -> str:
        req = request("cast-compose", character_ids=["a"])
        job, calls = run(req, answer, line("target", "a", self.SOURCE))
        self.assertEqual(calls[0]["user"]["original_target_rows"][0]["text"], "[MARK_1]私は[MARK_2]だめ[MARK_3]です[MARK_4]")
        rows = rows_of(job)
        return rows[0]["text"] if rows else self.SOURCE

    def test_masking_covers_tags_scopes_and_foreign_emoji(self) -> None:
        masked = mask_cast_composition_rows([{"text": self.SOURCE}], tags=True)
        self.assertEqual(masked[0]["text"], "[MARK_1]私は[MARK_2]だめ[MARK_3]です[MARK_4]")
        self.assertEqual(mask_cast_composition_rows([{"text": "😊あ"}])[0]["text"], "[EMOJI_1]あ")

    def test_markup_comes_back_around_rewritten_words(self) -> None:
        text = self.compose("R1|A|[MARK_1]僕は[MARK_2]ダメ[MARK_3]です[MARK_4]")
        self.assertEqual(text, "[calm]僕は<whisper>ダメ</whisper>です😊")

    def test_a_dropped_placeholder_never_loses_author_markup(self) -> None:
        text = self.compose("R1|A|[MARK_1]僕は[MARK_3]ダメです")
        for piece in ("[calm]", "<whisper>", "</whisper>", "😊"):
            self.assertEqual(text.count(piece), 1, text)
        self.assertEqual(re.sub(r"\[calm\]|</?whisper>|😊", "", text), "僕はダメです")

    def test_a_duplicated_placeholder_never_duplicates_markup(self) -> None:
        text = self.compose("R1|A|[MARK_1]僕は[MARK_1]ダメ[MARK_2][MARK_3][MARK_4]です")
        for piece in ("[calm]", "<whisper>", "</whisper>", "😊"):
            self.assertEqual(text.count(piece), 1, text)

    def test_markup_the_model_wrote_itself_is_removed_not_doubled(self) -> None:
        text = self.compose("R1|A|[MARK_1]僕は[MARK_2]ダメ[MARK_3]です[MARK_4][calm]🎉")
        self.assertEqual(text, "[calm]僕は<whisper>ダメ</whisper>です😊")

    def test_loose_placeholder_spellings_are_recognised(self) -> None:
        for spelling in ("[mark_1]", "MARK_1", "［MARK_1］", "[Mark 1]", "[MARK-1]", "mark1"):
            with self.subTest(spelling=spelling):
                text = self.compose(f"R1|A|{spelling}僕は[MARK_2]ダメ[MARK_3]です[MARK_4]")
                self.assertEqual(text, "[calm]僕は<whisper>ダメ</whisper>です😊")

    def test_loose_placeholders_never_leak_or_split_markup(self) -> None:
        for answer in ("R1|A|[mark_1]僕はダメです", "R1|A|MARK_4僕はMARK_1ダメです", "R1|A|［MARK_2］［MARK_1］僕は[mark_3]ダメです[MARK_4]",
                       "R1|A|[MARK_1]僕は[mark_1]ダメ[MARK_2][MARK_3][MARK_4]です"):
            with self.subTest(answer=answer):
                text = self.compose(answer)
                for piece in ("[calm]", "<whisper>", "</whisper>", "😊"):
                    self.assertEqual(text.count(piece), 1, text)
                self.assertNotRegex(text, r"(?i)mark")
                self.assertRegex(text, r"<whisper>[^<]*[^<\s\[\]😊][^<]*</whisper>")

    def test_a_scope_never_ends_up_empty(self) -> None:
        text = self.compose("R1|A|[MARK_1]僕は[MARK_2][MARK_3]です[MARK_4]")
        self.assertRegex(text, r"<whisper>[^<]*[^<\s\[\]😊][^<]*</whisper>")
        self.assertEqual((text.count("<whisper>"), text.count("</whisper>"), text.count("[calm]")), (1, 1, 1))
        self.assertEqual(restore_cast_composition_emojis("あ", self.SOURCE, tags=True).count("<whisper>"), 1)
        self.assertRegex(restore_cast_composition_emojis("あ", self.SOURCE, tags=True), r"<whisper>あ</whisper>")

    def test_author_words_that_look_like_placeholders_survive(self) -> None:
        for word in ("MARK_1", "mark1", "Mark 3", "mark-2", "［MARK_2］"):
            source = f"[calm]{word}はだめです😊"
            answers = (f"[MARK_1]{word}は[MARK_2]だめです", f"{word}はだめです", f"[MARK_2]{word}は[MARK_1]だめです")
            for answer in answers:
                with self.subTest(word=word, answer=answer):
                    text = restore_cast_composition_emojis(answer, source, tags=True)
                    self.assertEqual(text.count(word), 1, text)
                    self.assertEqual((text.count("[calm]"), text.count("😊")), (1, 1), text)

    def test_the_authors_own_strict_placeholder_is_never_corrupted(self) -> None:
        source = "[calm][MARK_1]はだめです😊"
        for answer in ("[MARK_1][MARK_1]は[MARK_2]だめです", "[MARK_1]はだめです", "[MARK_2][MARK_1]は[MARK_1]"):
            with self.subTest(answer=answer):
                self.assertIsNone(restore_cast_composition_emojis(answer, source, tags=True))
        job, _ = run(
            request("cast-compose", character_ids=["a"], line_ids=["one", "two"]),
            "R1|A|[MARK_1][MARK_1]は[MARK_2]だめです\nR2|A|[MARK_1]みっつ",
            line("one", "a", source), line("two", "a", "[calm]ふたつ"),
        )
        self.assertEqual([row["originalLineId"] for row in rows_of(job)], ["two"])
        self.assertEqual(rows_of(job)[0]["text"], "[calm]みっつ")

    def test_a_placeholder_after_a_letter_is_not_split_and_a_letter_before_mark_stays_the_authors(self) -> None:
        self.assertEqual(restore_cast_composition_emojis("OK[MARK_1]だね", "[calm]あ", tags=True), "OK[calm]だね")
        self.assertEqual(restore_cast_composition_emojis("x[MARK_1]だ", "😊あ", tags=True), "x😊だ")
        self.assertIn("xmark1", restore_cast_composition_emojis("xmark1あ", "[calm]あ", tags=True))

    def test_placeholder_shaped_tokens_the_author_never_wrote_are_stripped(self) -> None:
        for wrapper in ("[MARK_9]", "[MARK_3]", "［ＭＡＲＫ＿９］", "ＭＡＲＫ＿９", "[Mark 7]", "mark-8"):
            with self.subTest(wrapper=wrapper):
                text = restore_cast_composition_emojis(f"[MARK_1]僕は{wrapper}ダメ[MARK_2]です", self.SOURCE, tags=True)
                self.assertEqual(re.sub(r"</?whisper>|\[calm\]|😊", "", text), "僕はダメです")

    def test_author_words_survive_the_model_respelling_them(self) -> None:
        for written, echoed in (("Mark 12", "Mark12"), ("MARK 12", "mark 12"), ("ＭＡＲＫ１２", "MARK12"), ("Mark 2", "Mark2"),
                                ("mark-12", "MARK_12"), ("MARK_7", "［ＭＡＲＫ＿７］")):
            source = f"[calm]{written}はだめです😊"
            for answer in (f"[MARK_1]{echoed}は[MARK_2]だめです", f"{echoed}はだめです", f"[MARK_2]{echoed}は[MARK_1]だめです",
                           f"[MARK_1]{echoed}は[MARK_1]だめ[MARK_2]です"):
                with self.subTest(written=written, answer=answer):
                    text = restore_cast_composition_emojis(answer, source, tags=True)
                    self.assertEqual(text.count(echoed), 1, text)
                    self.assertEqual((text.count("[calm]"), text.count("😊")), (1, 1), text)

    def test_an_invented_placeholder_is_still_stripped_next_to_an_author_word(self) -> None:
        text = restore_cast_composition_emojis("[MARK_1]Mark12は[MARK_3]だめです[MARK_2]", "[calm]Mark 12はだめです😊", tags=True)
        self.assertEqual(text, "[calm]Mark12はだめです😊")

    def test_full_width_and_normalised_placeholders_still_restore(self) -> None:
        text = restore_cast_composition_emojis("［ＭＡＲＫ＿１］僕は［ＭＡＲＫ＿２］ダメ[mark_3]です ＭＡＲＫ＿４", self.SOURCE, tags=True)
        self.assertEqual(text, "[calm]僕は<whisper>ダメ</whisper>です 😊")

    def restore(self, answer: str, source: str) -> str | None:
        return restore_cast_composition_emojis(answer, source, tags=True)

    def assert_markup_kept(self, text: str | None, source: str) -> None:
        assert text is not None
        for marker in re.findall(r"</?[a-z]+>|\[[a-z ]+\]", source):
            self.assertEqual(text.count(marker), source.count(marker), (marker, text))

    def test_a_valid_pair_that_cannot_be_placed_rejects_the_row(self) -> None:
        source = "<whisper>あの</whisper><slow>さ</slow>"
        self.assertIsNone(self.restore("あ", source))  # two sequential scopes cannot share one character
        self.assertIsNone(self.restore("", "<whisper>あ</whisper>"))  # the model deleted what the scope wrapped
        self.assert_markup_kept(self.restore("かきく", "<whisper>あ</whisper>"), "<whisper>あ</whisper>")  # room enough: placed

    def test_valid_pairs_are_restored_whole_when_there_is_room(self) -> None:
        source = "<whisper>あの</whisper><slow>さ</slow>"
        for answer in ("あの", "あのさ", "あのさあ、ええと"):
            with self.subTest(answer=answer):
                text = self.restore(answer, source)
                self.assert_markup_kept(text, source)
                self.assertEqual(re.sub(r"</?(?:whisper|slow)>", "", text or ""), answer)
                self.assertRegex(text or "", r"<whisper>[^<]+</whisper><slow>[^<]+</slow>")
        nested = "<whisper><slow>あい</slow></whisper>"
        self.assert_markup_kept(self.restore("あ", nested), nested)

    def test_adjacent_same_name_scopes_may_merge_when_the_text_is_short(self) -> None:
        source = "<soft>あ</soft><soft>い</soft>"
        self.assertEqual(self.restore("う", source), "<soft>う</soft>")
        self.assert_markup_kept(self.restore("うえ", source), source)

    def test_markers_already_broken_in_the_authors_text_are_restored_as_they_were(self) -> None:
        for source in ("<whisper>あいう", "あい</whisper>う", "<whisper>あ<slow>い</whisper>う</slow>", "<soft><soft>あ</soft>い</soft>"):
            for answer in ("かきく", "か", "かきくけこ"):
                with self.subTest(source=source, answer=answer):
                    self.assert_markup_kept(self.restore(answer, source), source)

    def test_intact_placeholders_give_the_source_markup_exactly(self) -> None:
        for source in ("<whisper>あ<slow>い</whisper>う</slow>", "[calm]あ<whisper>い</whisper>う😊", "<whisper>あいう"):
            with self.subTest(source=source):
                masked = mask_cast_composition_rows([{"text": source}], tags=True)[0]["text"]
                self.assertEqual(self.restore(masked.replace("あ", "か").replace("い", "き").replace("う", "く"), source),
                                 source.replace("あ", "か").replace("い", "き").replace("う", "く"))

    def test_a_line_with_nothing_spoken_is_dropped(self) -> None:
        req = request("cast-compose", character_ids=["a"])
        job, _ = run(req, "R1|A|[MARK_1]", line("target", "a", self.SOURCE))
        self.assertEqual(job["status"], "failed")  # the same outcome as a response without any usable line
        self.assertNotIn("groups", job)

    def test_emoji_job_restore_is_unchanged(self) -> None:
        self.assertEqual(restore_cast_composition_emojis("[EMOJI_1]僕です", "😊私です"), "😊僕です")
        self.assertEqual(restore_cast_composition_emojis("僕です", "😊私です"), "😊僕です")


class ApplyTests(V5Case):
    def test_applying_a_row_with_free_tags_stores_no_reason(self) -> None:
        generated = "A|おはよう。||tags=soft chuckle@line_end~小さく笑う|rate=1.0"
        value = project(line("target", "a", "前の台詞です。"))
        job, _ = run(request("rewrite"), generated)
        saved: dict[str, Any] = {}
        with (
            patch("server.modules.project_repository.read_project", return_value=value),
            patch("server.modules.project_repository.write_project", side_effect=lambda p: saved.update(project=p)),
        ):
            apply_script_assistant_proposal(ScriptAssistantApplyRequest(
                proposal_id=job["proposalId"], source_signature=job["sourceSignature"],
                accepted_row_ids=[rows_of(job)[0]["id"]],
            ))
        applied = saved["project"]["scenes"][0]["lines"][0]
        self.assertEqual(applied["text"], "おはよう。[soft chuckle]")
        self.assertNotIn("freeTags", applied)
        self.assertNotIn("小さく笑う", json.dumps(applied, ensure_ascii=False))


class BaseDeliveryTests(V5Case):
    def _apply(self, job: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
        saved: dict[str, Any] = {}
        with (
            patch("server.modules.project_repository.read_project", return_value=value),
            patch("server.modules.project_repository.write_project", side_effect=lambda p: saved.update(project=p)),
        ):
            apply_script_assistant_proposal(ScriptAssistantApplyRequest(
                proposal_id=job["proposalId"], source_signature=job["sourceSignature"],
                accepted_row_ids=[rows_of(job)[0]["id"]],
            ))
        return saved["project"]["scenes"][0]["lines"][0]

    def test_prompts_ask_for_the_base_as_a_line_start_tag_and_list_the_variant_candidates(self) -> None:
        for operation, answer in (("insert", "A|おはよう。||tags=NONE"), ("rewrite", "A|おはよう。||tags=NONE"), ("paraphrase", "R1|A|おはよう。")):
            with self.subTest(operation=operation):
                _, calls = run(request(operation), answer)
                self.assertIn("calm, deadpan@line_start", calls[0]["system"])
                self.assertNotIn("=NONE", calls[0]["system"])
                self.assertIn("cheerful, animated", calls[0]["system"])

    def test_a_v41_job_ignores_base_and_keeps_its_record(self) -> None:
        req = request("insert", expression_control="emoji", tag_expressions=False, cast_settings={})
        job, calls = run(req, "A|おはよう。||emoji=NONE|base=calm")
        self.assertNotIn("base", calls[0]["system"])
        self.assertNotIn("baseDelivery", rows_of(job)[0])

    def test_an_inserted_row_carries_the_proposed_base(self) -> None:
        job, _ = run(request("insert"), "A|おはよう。||tags=NONE|base=calm, deadpan|rate=1.1")
        self.assertEqual(rows_of(job)[0]["baseDelivery"], ["calm", "deadpan"])
        job, _ = run(request("insert"), "A|おはよう。||base=soft breathy giggle|rate=1.1")
        self.assertNotIn("baseDelivery", rows_of(job)[0])
        self.assertEqual(rows_of(job)[0]["speechRate"], 1.1)

    def test_an_off_cast_gets_no_base(self) -> None:
        req = request("insert", cast_settings={"a": {"tag_expressions": True}, "b": {"tag_expressions": False}})
        job, _ = run(req, "B|おはよう。||base=calm|rate=1.2")
        self.assertNotIn("baseDelivery", rows_of(job)[0])

    def test_a_cut_base_item_is_dropped(self) -> None:
        job, _ = run(request("insert"), "A|おはよう。||tags=calm@line_start|base=cal", cut=True)
        self.assertEqual((rows_of(job)[0]["text"], rows_of(job)[0]["baseDelivery"]), ("おはよう。", ["calm"]))

    def test_a_rewritten_row_is_a_new_performance_that_carries_only_the_proposed_base(self) -> None:
        source = line("target", "a", "前の台詞です。", baseDelivery=["gentle"])
        changed, _ = run(request("rewrite"), "A|えっ、本当に？||base=surprised", source)
        self.assertEqual(rows_of(changed)[0]["baseDelivery"], ["surprised"])
        silent, _ = run(request("rewrite"), "A|えっ、本当に？||tags=NONE|rate=1.0", source)
        self.assertNotIn("baseDelivery", rows_of(silent)[0])

    def test_a_paraphrased_row_keeps_the_old_base_unless_the_model_changes_or_clears_it(self) -> None:
        source = line("target", "a", "前の台詞です。", baseDelivery=["gentle"])
        kept, _ = run(request("paraphrase"), "R1|A|言い換えた台詞です。||tags=NONE", source)
        self.assertEqual(rows_of(kept)[0]["baseDelivery"], ["gentle"])
        changed, _ = run(request("paraphrase"), "R1|A|言い換えた台詞です。||base=calm", source)
        self.assertEqual(rows_of(changed)[0]["baseDelivery"], ["calm"])
        cleared, _ = run(request("paraphrase"), "R1|A|言い換えた台詞です。||base=none", source)
        self.assertNotIn("baseDelivery", rows_of(cleared)[0])
        rejected, _ = run(request("paraphrase"), "R1|A|言い換えた台詞です。||base=怒って", source)
        self.assertEqual(rows_of(rejected)[0]["baseDelivery"], ["gentle"])

    def test_cast_compose_ignores_base_and_keeps_the_line_base(self) -> None:
        req = request("cast-compose", character_ids=["a"])
        source = line("target", "a", "私はだめです", baseDelivery=["gentle"])
        job, _ = run(req, "R1|A|僕はだめです||base=calm", source)
        self.assertEqual(rows_of(job)[0]["baseDelivery"], ["gentle"])
        plain, _ = run(req, "R1|A|僕はだめです||base=calm", line("target", "a", "私はだめです"))
        self.assertNotIn("baseDelivery", rows_of(plain)[0])

    def test_applying_stores_the_base_on_the_replaced_line(self) -> None:
        source = line("target", "a", "前の台詞です。", baseDelivery=["gentle"])
        job, _ = run(request("rewrite"), "A|えっ、本当に？||base=surprised", source)
        self.assertEqual(self._apply(job, project(source))["baseDelivery"], ["surprised"])
        source = line("target", "a", "前の台詞です。", baseDelivery=["gentle"])
        job, _ = run(request("paraphrase"), "R1|A|言い換えた台詞です。||tags=NONE", source)
        self.assertEqual(self._apply(job, project(source))["baseDelivery"], ["gentle"])
        source = line("target", "a", "前の台詞です。", baseDelivery=["gentle"])
        job, _ = run(request("paraphrase"), "R1|A|言い換えた台詞です。||base=none", source)
        self.assertNotIn("baseDelivery", self._apply(job, project(source)))


class V41Tests(V5Case):
    def test_v41_body_loses_leaked_v5_markup_only(self) -> None:
        req = request("insert", expression_control="emoji", tag_expressions=False, cast_settings={})
        job, _ = run(req, "A|[calm]おはよう。||emoji=NONE")
        self.assertEqual(rows_of(job)[0]["text"], "おはよう。")
        self.assertNotIn("freeTags", rows_of(job)[0])

    def test_v41_cast_compose_keeps_author_text_untouched(self) -> None:
        req = request("cast-compose", character_ids=["a"], expression_control="emoji", tag_expressions=False, cast_settings={})
        job, calls = run(req, "R1|A|[EMOJI_1][calm]言い直し。", line("target", "a", "😊[calm]前の台詞です。"))
        self.assertEqual(calls[0]["user"]["original_target_rows"][0]["text"], "[EMOJI_1][calm]前の台詞です。")
        self.assertEqual(rows_of(job)[0]["text"], "😊[calm]言い直し。")


if __name__ == "__main__":
    unittest.main()
