"""Long local drafts: the speaker's name in the text, and copies on a long history (2026-12-11).

Replayed from the built-in oMLX Gemma 4 26B-A4B 4-bit records of 2026-12-11 (no LLM call):

- ai_job_ef3fa871c88f (60 minutes, context 32,768) and ai_job_f4ca3339a221 (30 minutes, context 8,192): 112 of 380 and
  50 of 157 accepted texts began with the speaker's name and a bar ("悠希|ふふ。…"). The model wrote an extra name
  column, "NORMAL|B|悠希|台詞||tags=…": every row of the first response of both jobs (an identical prompt in
  ai_job_1f0566e3280f got none), and later whole responses while such lines were in the history it was sent
  ("B|悠希|…"). The parser kept the column as text, so the history showed it again; the 8,192 job stopped writing it
  once its 16-line window no longer held such a line.
- ai_job_ef3fa871c88f sent all 379 accepted lines (32,768 never needed a cut): calls with copied lines began at about
  100 lines of history and grew with it (215 lines dropped; the two ending calls kept 3 of 87 and 1 of 61 lines, so the
  ending was never written), while the 8,192 jobs, sent 16-31 lines, dropped 4 and 10 lines in a whole script.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from unittest.mock import patch

from server.app import DraftRequest
from server.registry import deps
from server.modules.dialogue_text_hygiene import cast_speaker_names
from server.modules.draft_dialogue import _dialogue_contract, _speaker_maps, normalize_draft_dialogue
from server.modules.draft_dialogue_prompt import dialogue_expression
from server.modules.draft_history_fit import (
    HISTORY_WINDOW_LINES, HISTORY_WINDOW_STEP, fit_history, protected_start, window_start,
)
from server.modules.draft_scoped_protocol import parse_scoped_dialogue
from server.modules.llm_contracts import merge_record_fields
from server.modules.llm_token_ratio import runs_locally
from test_draft_late_copies_and_ending import _ending_call, _run
from test_draft_small_context_history import SYSTEM, _user

ALIASES = {"character_49aea3039a98": "A", "character_e7da424d9744": "B"}
# The names of the recorded cast's compiled profiles (participating_casts of dialogue-01-request.json).
CAST = [
    {"cast": "A", "name": "ことは", "profile": "名前: ことは\n名前のふりがな: ことは\n一人称: 私"},
    {"cast": "B", "name": "御上悠希", "profile": "苗字: 御上\n苗字のふりがな: おかみ\n名前: 悠希\n名前のふりがな: ゆうき\n"
                                              "愛称: ユウ／先生\n一人称: 私"},
]
# ai_job_ef3fa871c88f dialogue-01.txt, the first three rows as the model wrote them.
RECORDED_01 = (
    "::SOURCE|D1.1\n"
    "NORMAL|B|悠希|こんなに静かな夜は、研究室でも滅多にありませんね。||tags=calm@line_start|rate=1.05|gap=1.00|direction=穏やかに\n"
    "NORMAL|A|ことは|ふふ、そうですね。……まるで、昔の時間がそのまま残っているようです。||tags=gentle@line_start|rate=1.00"
    "|gap=0.80|direction=慈愛に満ちて\n"
    "NORMAL|B|悠希|少しは、今の時代にも慣れていただけたでしょうか？ あなたの様子を見ていると、時折……||tags=gentle|rate=1.05"
    "|gap=0.50|direction=優しく問いかける\n"
    "::SOURCE_END|D1.1"
)
# The history lines the next requests rendered from those accepted texts (dialogue-05-request.json).
RECORDED_HISTORY = "B|悠希|こんなに静かな夜は、研究室でも滅多にありませんね。"
# History lines sent with each of ai_job_ef3fa871c88f's 68 dialogue calls.
HISTORY_32K = [0, 8, 18, 28, 38, 48, 57, 67, 76, 87, 97, 107, 110, 116, 127, 135, 145, 146, 148, 148, 149, 164, 176,
               185, 193, 193, 205, 206, 207, 215, 226, 227, 233, 233, 239, 243, 243, 254, 254, 264, 270, 273, 274, 276,
               280, 283, 284, 293, 293, 293, 293, 293, 293, 293, 293, 317, 327, 337, 352, 360, 360, 361, 366, 372, 376,
               376, 376, 379]


# A whole 60-minute history: one finished scene per ten lines.
LINES = [{"character_id": "AB"[index % 2], "text": f"確定した台詞その{index}です。", "development_id": f"S{index // 10}"}
         for index in range(400)]


def _request(provider: str = "scena-local", model: str = "mlx-community--gemma-4-26b-a4b-it-4bit") -> DraftRequest:
    return DraftRequest(base_url="http://127.0.0.1:1", model=model, provider=provider, api_key="",
                        character_ids=list(ALIASES), target_minutes=60, theme="再会", expression_control="tags",
                        tag_expressions=True)


def _contract():
    request = _request()
    return _dialogue_contract(request, dialogue_expression(request, ALIASES), cast_alias_by_id=ALIASES,
                              cast_context=CAST, development_ids=["D1.1"])


def _parse(content: str) -> list[dict]:
    allowed, aliases = _speaker_maps(ALIASES, CAST)
    return parse_scoped_dialogue(content, owned_source="D1.1", allowed_speakers=allowed, speaker_aliases=aliases,
                                 expression_control="tags", speaker_names=cast_speaker_names(CAST, "cast"))["lines"]


class NameColumnTests(unittest.TestCase):
    def test_the_recorded_rows_lose_the_name_column_and_keep_their_fields(self) -> None:
        lines = _parse(RECORDED_01)
        self.assertEqual([(line["character_id"], line["text"]) for line in lines], [
            ("B", "こんなに静かな夜は、研究室でも滅多にありませんね。"),
            ("A", "ふふ、そうですね。……まるで、昔の時間がそのまま残っているようです。"),
            ("B", "少しは、今の時代にも慣れていただけたでしょうか？ あなたの様子を見ていると、時折……")])
        self.assertEqual(lines[0]["integrated_direction"]["direction"], "穏やかに")
        self.assertEqual(lines[0]["integrated_direction_source_text"], lines[0]["text"])
        self.assertTrue(all(line.get("source_complete") for line in lines))

    def test_the_history_no_longer_shows_the_column(self) -> None:
        accepted = normalize_draft_dialogue({"lines": _parse(RECORDED_01)}, permitted={"A", "B"},
                                            character_name_to_id={}, chapter_index=0)
        rendered = deps.draft_dialogue_prompt_records(accepted["lines"], {"A": "A", "B": "B"})
        self.assertNotIn("悠希|", rendered)
        self.assertTrue(rendered.startswith(RECORDED_HISTORY.replace("悠希|", "")))

    def test_full_names_readings_nicknames_and_a_full_width_bar_are_labels_too(self) -> None:
        rows = "\n".join(f"NORMAL|B|{name}{bar}台詞です。||rate=1.00"
                         for name, bar in (("御上悠希", "|"), ("ゆうき", "|"), ("ユウ", "｜"), ("悠希", " | ")))
        self.assertEqual([line["text"] for line in _parse(rows)], ["台詞です。"] * 4)

    def test_another_cast_members_name_in_the_text_stays(self) -> None:
        lines = _parse("NORMAL|A|悠希さん、こちらです。||rate=1.00\nNORMAL|A|ことは|悠希|は、ここに。||rate=1.00")
        self.assertEqual(lines[0]["text"], "悠希さん、こちらです。")
        self.assertNotIn("speaker_label_conflict", lines[0])
        self.assertEqual(lines[1]["text"], "悠希|は、ここに。")  # only one leading label is a column

    def test_a_column_naming_another_speaker_rejects_only_that_row(self) -> None:
        content = ("NORMAL|A|ことは|ええ、そうですね。||rate=1.00\n"
                   "NORMAL|A|悠希|では、始めましょう。||rate=1.05\n"
                   "NORMAL|B|悠希|はい。||rate=1.00")
        contract = _contract()
        records = contract.legacy_parser(content)
        self.assertEqual([record["speaker"] for record in records], ["A", None, "B"])
        self.assertEqual(records[1]["text"], "では、始めましょう。")
        accepted, manifest = merge_record_fields(records, contract)
        self.assertEqual([(record["speaker"], record["text"]) for record in accepted],
                         [("A", "ええ、そうですね。"), ("B", "はい。")])
        self.assertIn({"status": "rejected", "reason": "invalid_field", "owner": "D1.1", "field": "speaker"}, manifest)

    def test_a_name_row_after_a_written_or_real_break_is_its_own_row(self) -> None:
        for gap in ("\\n", "\\\\n", "\n"):
            lines = _parse(f"NORMAL|A|ことは|ええ。{gap}悠希|そうですね。||rate=1.00")
            self.assertEqual([(line["character_id"], line["text"]) for line in lines],
                             [("A", "ええ。"), ("B", "そうですね。")], gap)

    def test_a_doubled_column_goes_too(self) -> None:
        # ai_job_f4ca3339a221 dialogue-03, row 8: the history's "B|悠希|…" rows written with one more column.
        recorded = "NORMAL|B|悠希|悠希|ええ。もちろんです。||tags=determined@line_start|rate=1.10|gap=1.50|direction=確かな意志を込めて"
        self.assertEqual(_parse(recorded)[0]["text"], "ええ。もちろんです。")

    def test_a_given_name_in_the_speaker_column_names_its_cast_member(self) -> None:
        # ai_job_046601523641 dialogue-05 row 4: dropped before, as "悠希" was not a display name.
        recorded = "NORMAL|悠希|……迷い込んでしまった、ですか？||tags=serious@line_start|rate=1.05|gap=1.50|direction=問いかけるように"
        self.assertEqual([(line["character_id"], line["text"]) for line in _parse(recorded)],
                         [("B", "……迷い込んでしまった、ですか？")])

    def test_a_row_without_the_column_is_unchanged(self) -> None:
        self.assertEqual(_parse("NORMAL|A|……はい。悠希さんがいてくださるから。||rate=1.00")[0]["text"],
                         "……はい。悠希さんがいてくださるから。")


class HistoryWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = {"jobContext": 32768}
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = self.profile
        self.addCleanup(setattr, deps.DRAFT_LLM_THREAD_CONTEXT, "capability_profile", None)

    def fit(self, count: int, *, window: bool, lines=LINES, source: str = "D9.1") -> int:
        lines = lines[:count]
        _, start = fit_history(SYSTEM, lambda start, compacted: _user(lines, start, (), compacted, 400, source),
                               lines, [source], 400, window=window)
        return start

    def test_the_window_keeps_40_to_71_lines_in_steps_of_two_blocks(self) -> None:
        self.assertEqual((HISTORY_WINDOW_LINES, HISTORY_WINDOW_STEP), (40, 32))
        self.assertEqual([window_start(count) for count in (0, 40, 71, 72, 103, 104, 379)], [0, 0, 0, 32, 32, 64, 320])
        for count in range(0, 400):
            self.assertTrue(HISTORY_WINDOW_LINES <= count - window_start(count) < HISTORY_WINDOW_LINES
                            + HISTORY_WINDOW_STEP or count < HISTORY_WINDOW_LINES)

    def test_the_recorded_60_minute_job_would_have_sent_at_most_71_lines(self) -> None:
        starts = []
        for count in HISTORY_32K:
            self.assertEqual(self.fit(count, window=True), window_start(count))
            starts.append(window_start(count))
        self.assertEqual(starts, sorted(starts))  # forward only: append-only between two moves
        self.assertLessEqual(max(count - start for count, start in zip(HISTORY_32K, starts)), 71)
        self.assertEqual(len(set(starts)), 11)  # the cached history restarts 10 times in 68 calls
        self.assertEqual(sum(HISTORY_32K), 14958)
        self.assertEqual(sum(count - start for count, start in zip(HISTORY_32K, starts)), 3598)

    def test_without_the_window_a_large_context_sends_everything(self) -> None:
        self.assertEqual(self.fit(232, window=False), 0)
        self.assertEqual(self.fit(232, window=True), window_start(232))

    def test_a_continued_scene_keeps_its_own_lines(self) -> None:
        own = [{"character_id": "A", "text": "続きの台詞です。", "development_id": "D9.1"} for _ in range(60)]
        lines = [*LINES[:200], *own]
        start = self.fit(len(lines), window=True, lines=lines)
        self.assertEqual(start, min(window_start(len(lines)), protected_start(lines, ["D9.1"])))
        self.assertLessEqual(start, 200)
        lines = [*LINES[:200], *own, *own]
        self.assertEqual(self.fit(len(lines), window=True, lines=lines), 200)  # the scene's own 120 lines stay

    def test_only_a_local_model_reads_the_window(self) -> None:
        self.assertTrue(runs_locally("scena-local", "mlx-community--gemma-4-26b-a4b-it-4bit"))
        self.assertTrue(runs_locally("ollama", "gemma4:12b"))
        self.assertFalse(runs_locally("ollama", "gpt-oss:120b-cloud"))
        self.assertFalse(runs_locally("openai", "claude-sonnet-5-5"))  # the Anthropic card's provider
        self.assertFalse(runs_locally("openai", "gpt-5"))

    def test_the_dialogue_call_asks_for_the_window_on_a_local_model_only(self) -> None:
        seen = []

        def stop(*_args, **kwargs):
            seen.append(kwargs["window"])
            raise RuntimeError("stop")
        for provider, model in (("scena-local", "gemma"), ("openai", "claude-sonnet-5-5")):
            with patch("server.modules.draft_dialogue.fit_history", side_effect=stop), \
                    self.assertRaisesRegex(RuntimeError, "stop"):
                deps.generate_draft_dialogue(
                    _request(provider, model), cast_context=CAST, plan={"story_bible": "x", "chapters": []},
                    chapter=[{"title": "1", "beats": ["D1.1|再会"]}], chapter_index=0, requested_characters=300,
                    remaining_characters=900, accepted_dialogue={"lines": []}, continuity_state="",
                    token_budget=1408, cast_alias_by_id=ALIASES, source_targets={"D1.1": 300})
        self.assertEqual(seen, [True, False])


class EndingCopyTests(unittest.TestCase):
    def test_a_mostly_copied_ending_does_not_use_up_its_attempts(self) -> None:
        run = _run(["D8.5", "D8.6"], {"D8.5": 900, "D8.6": 900})
        # Calls 67 and 68: 3 of 87 and 1 of 61 lines kept (72 and 47 characters), the rest copies.
        _ending_call(run, new=72, reported=False, discarded=84, piece=0, target=900)
        _ending_call(run, new=47, reported=False, discarded=60, piece=0, target=828)
        self.assertTrue(run.ending_pending)  # recorded: the job ended here without its ending
        self.assertEqual(run.ending_copy_refunds, 2)
        _ending_call(run, new=700, reported=True, discarded=0, piece=0, target=781)
        self.assertIn("D8.6", run.completed)

    def test_an_ending_with_as_many_new_lines_as_copies_still_counts(self) -> None:
        run = _run(["D8.5", "D8.6"], {"D8.5": 900, "D8.6": 900})
        _ending_call(run, new=300, reported=False, discarded=1, piece=0, target=900)
        self.assertEqual(run.ending_copy_refunds, 0)
        # Not a copy refund: 300 of 900 characters is short of the ending's share (test_draft_tail_leaks_and_ending).
        self.assertEqual(run.ending_fresh, {"total": 300, "refunds": 1})
        _ending_call(run, new=400, reported=True, discarded=1, piece=0, target=600)
        self.assertEqual(run.attempt_counts["D8.6"], 1)
        self.assertIn("D8.6", run.completed)


if __name__ == "__main__":
    unittest.main()
