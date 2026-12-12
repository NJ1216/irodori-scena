"""Long local drafts: direction and field residue in the text, and a short ending (2026-12-11).

Replayed from the built-in oMLX Gemma 4 26B-A4B 4-bit records of 2026-12-11 (no LLM call):

- ai_job_25f26fc91a14 (30 minutes, context 8,192): five accepted texts kept a stage direction in double braces,
  "……。{{A: 窓の外の夜風を見つめて}}……。貴方が…". The model first wrote one in dialogue-17 (its request held no
  braces), and dialogue-18 to dialogue-21 repeated the form while such lines were in the 16-line history window.
  dialogue-32 wrote its six rows on one physical line with written "\\n" breaks, each row's fields after a break behind
  a stray column and the speaker ("…知っている。\\n\\tnon-existent|B|thoughtful@line_start|rate=1.00|…"); the texts
  kept "\\tnon-existent|B|thoughtful". The system prompt was identical in all 37 calls (6,499 characters); the small
  context cut only history lines, never the rules or the example row.
- ai_job_7f64ec6b723e (60 minutes, context 32,768): the ending D8.5 was asked for 900 characters, wrote 10 lines
  (155 characters kept, all new) closing with "ええ。共に。」「さあ、行こう。」「はい。" and its end marker, and was
  accepted as finished on that flag. Before it, D8.2-D8.4 had kept a closing line nine times
  ("ああ。さあ、行きましょう。"), short enough for the duplicate filter to keep.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

import server.app  # noqa: F401
from server.registry import deps
from server.modules import draft_scene_settlement as settlement
from server.modules.dialogue_text_hygiene import cast_speaker_names, lift_braced_directions, split_field_residue
from server.modules.draft_dialogue import _speaker_maps, normalize_draft_dialogue
from server.modules.draft_scoped_protocol import parse_scoped_dialogue
from test_draft_late_copies_and_ending import _ending_call, _run
from test_draft_name_column_and_history_window import ALIASES, CAST

BS = "\\"
# dialogue-17 row 5 and dialogue-20 row 7, as the model wrote them.
RECORDED_17 = ("NORMAL|A|……。{{A: 窓の外の夜風を見つめて}}……。貴方が背負う荷がどれほど重くとも、私はその歩みを支える杖で"
               "ありたいのです。||tags=determined@line_start|rate=1.10|gap=1.00|direction=揺るぎない意志で")
RECORDED_20 = ("NORMAL|B|……。{{B: 震える手で眼鏡を外し、決意を込めて}}……。そうね。逃げるために解読したんじゃないわ。"
               "この結末を、書き換えるために。||tags=serious, determined@line_end|rate=1.15|gap=1.00"
               "|direction=自分に言い聞かせるように、力強く")
# dialogue-32, the first two of its six rows (one physical line).
RECORDED_32 = (f"NORMAL|B|データは残酷なほど明確だわ。……それでも、引き返せないことを知っている。{BS}n{BS}tnon-existent|B|"
               f"thoughtful@line_start|rate=1.00|gap=0.80|direction=覚悟を決めたように{BS}nNORMAL|A|はい。私たちが、"
               f"この理を正すための礎となります。{BS}n{BS}tnon-existent|A|thoughtful@line_start|rate=1.00|gap=0.80"
               f"|direction=静かな決意を込めて")


def _parse(row: str, source: str = "D5.2") -> list[dict]:
    allowed, aliases = _speaker_maps(ALIASES, CAST)
    content = f"::SOURCE|{source}\n{row}\n::SOURCE_END|{source}"
    return parse_scoped_dialogue(content, owned_source=source, allowed_speakers=allowed, speaker_aliases=aliases,
                                 expression_control="tags", speaker_names=cast_speaker_names(CAST, "cast"))["lines"]


def _owns(speaker: str):
    return lambda alias: alias == speaker


class BracedDirectionTests(unittest.TestCase):
    def test_the_recorded_rows_lose_the_braces_and_keep_their_direction(self) -> None:
        line = _parse(RECORDED_17)[0]
        self.assertEqual(line["text"], "……。……。貴方が背負う荷がどれほど重くとも、私はその歩みを支える杖でありたいのです。")
        self.assertEqual(line["integrated_direction"]["direction"], "揺るぎない意志で")  # the field is kept
        self.assertEqual(line["integrated_direction_source_text"], line["text"])
        line = _parse(RECORDED_20, "D6.3")[0]
        self.assertEqual(line["text"], "……。……。そうね。逃げるために解読したんじゃないわ。この結末を、書き換えるために。")

    def test_an_owned_direction_fills_an_empty_field_only(self) -> None:
        text = "……。{{A: 窓の外の夜風を見つめて}}……。貴方が。"
        self.assertEqual(lift_braced_directions(text, {"rate": "1.00"}, _owns("A")),
                         ("……。……。貴方が。", {"rate": "1.00", "direction": "窓の外の夜風を見つめて"}))
        self.assertEqual(lift_braced_directions("{{静かに}}はい。", {}, _owns("A")), ("はい。", {"direction": "静かに"}))
        # Another speaker's direction, or a second one, is only removed.
        self.assertEqual(lift_braced_directions(text, {}, _owns("B")), ("……。……。貴方が。", {}))
        self.assertEqual(lift_braced_directions("{{A: 笑って}}はい。{{A: 頷いて}}", {}, _owns("A")),
                         ("はい。", {"direction": "笑って"}))

    def test_text_without_braces_or_with_only_braces_is_unchanged(self) -> None:
        self.assertEqual(lift_braced_directions("ふふ。{笑}", {}, _owns("A")), ("ふふ。{笑}", {}))
        self.assertEqual(lift_braced_directions("{{A: 笑って}}", {}, _owns("A")), ("{{A: 笑って}}", {}))


class FieldResidueTests(unittest.TestCase):
    def test_the_recorded_rows_get_their_fields_back(self) -> None:
        lines = _parse(RECORDED_32, "D7.3")
        self.assertEqual([(line["character_id"], line["text"]) for line in lines], [
            ("B", "データは残酷なほど明確だわ。……それでも、引き返せないことを知っている。"),
            ("A", "はい。私たちが、この理を正すための礎となります。")])
        self.assertEqual(lines[0]["integrated_direction"], {"tags": "thoughtful@line_start", "rate": "1.00",
                                                            "gap": "0.80", "direction": "覚悟を決めたように"})

    def test_another_speakers_residue_is_cut_and_its_fields_dropped(self) -> None:
        payload = f"はい。{BS}n{BS}tnon-existent|B|calm@line_start|rate=1.20"
        self.assertEqual(split_field_residue(payload, _owns("A"), tags=True), "はい。")
        self.assertEqual(split_field_residue(payload, _owns("B"), tags=True), "はい。||tags=calm@line_start|rate=1.20")

    def test_ordinary_rows_are_left_alone(self) -> None:
        for payload in ("はい。||rate=1.00", f"はい。{BS}nそうです。||rate=1.00", "A|B|はい。", "はい。"):
            self.assertEqual(split_field_residue(payload, _owns("A"), tags=True), payload)

    def test_the_history_no_longer_shows_braces_or_residue(self) -> None:
        lines = _parse(RECORDED_17) + _parse(RECORDED_32, "D5.2")
        accepted = normalize_draft_dialogue({"lines": lines}, permitted={"A", "B"}, character_name_to_id={},
                                            chapter_index=0)
        rendered = deps.draft_dialogue_prompt_records(accepted["lines"], {"A": "A", "B": "B"})
        for leak in ("{{", "}}", "non-existent", BS, "|B|thoughtful"):
            self.assertNotIn(leak, rendered)


class EndingShareTests(unittest.TestCase):
    def test_the_recorded_short_ending_is_continued(self) -> None:
        run = _run(["D8.4", "D8.5"], {"D8.4": 900, "D8.5": 900})
        _ending_call(run, new=155, reported=True, discarded=1, piece=0, target=900)  # dialogue-54
        self.assertNotIn("D8.5", run.completed)  # recorded: finished, endingCompleted true
        self.assertTrue(run.ending_pending)
        self.assertEqual(run.attempt_counts["D8.5"], 0)  # new lines short of the share keep both attempts
        _ending_call(run, new=300, reported=True, discarded=0, piece=0, target=745)
        self.assertTrue(run.ending_pending)  # 455 of 900, under 70%
        _ending_call(run, new=250, reported=True, discarded=0, piece=0, target=445)
        self.assertIn("D8.5", run.completed)  # 705 of 900
        self.assertFalse(run.ending_pending)

    def test_short_endings_stop_after_their_refunds_and_two_attempts(self) -> None:
        run = _run(["D8.4", "D8.5"], {"D8.4": 900, "D8.5": 900})
        calls = 0
        while run.ending_pending:
            calls += 1
            _ending_call(run, new=40, reported=True, discarded=0, piece=0, target=900)
        self.assertEqual(calls, settlement.ENDING_SHORT_REFUNDS + 2)
        self.assertNotIn("D8.5", run.completed)

    def test_a_continuation_raises_the_call_cap_and_the_cap_keeps_the_end_marker(self) -> None:
        run = _run(["D8.4", "D8.5"], {"D8.4": 900, "D8.5": 900})
        run.calls, run.call_limit, run.reserve_limit = 107, 107, 61  # the ending's call was the cap's last one
        _ending_call(run, new=155, reported=True, discarded=0, piece=0, target=900)
        self.assertEqual((run.call_limit, run.reserve_limit), (108, 62))  # room for the continuation
        self.assertTrue(run.ending_pending)
        run.ending_fresh["refunds"] = settlement.ENDING_SHORT_REFUNDS  # all used: no more room is made
        run.calls = 108
        _ending_call(run, new=100, reported=True, discarded=0, piece=0, target=745)
        self.assertEqual(run.call_limit, 108)
        self.assertIn("D8.5", run.completed)  # exactly at the cap, the end marker is accepted
        self.assertFalse(run.ending_pending)

    def test_under_the_cap_a_short_end_marker_is_still_continued(self) -> None:
        run = _run(["D8.4", "D8.5"], {"D8.4": 900, "D8.5": 900})
        run.calls, run.call_limit, run.reserve_limit = 106, 107, 61
        run.ending_fresh = {"total": 0, "refunds": settlement.ENDING_SHORT_REFUNDS}
        _ending_call(run, new=155, reported=True, discarded=0, piece=0, target=900)
        self.assertNotIn("D8.5", run.completed)
        self.assertTrue(run.ending_pending)  # its second ordinary attempt still fits under the cap

    def test_copies_of_accepted_lines_do_not_write_the_ending(self) -> None:
        prior = ["ああ。さあ、行きましょう。", "……ええ。さあ、行きましょう。"]
        lines = [{"development_id": "D8.5", "text": text} for text in
                 ("ああ。さあ、行きましょう。", "ええ。共に。", "ええ。共に。", "さあ、行こう。")]
        self.assertEqual(settlement.fresh_characters_by_source(lines, prior), {"D8.5": 6 + 7})
        run = _run(["D8.4", "D8.5"], {"D8.4": 100, "D8.5": 100})
        run.prior_texts = ["あ" * 80]
        _ending_call(run, new=80, reported=True, discarded=0, piece=0, target=100)  # one copied line of 80
        self.assertNotIn("D8.5", run.completed)
        self.assertEqual(run.ending_fresh["total"], 0)

    def test_a_middle_scene_and_a_short_draft_keep_their_rules(self) -> None:
        run = _run(["D8.4", "D8.5"], {"D8.4": 900, "D8.5": 900})
        self.assertEqual(settlement.settle_ending_call(run, ["D8.4"], {"D8.4"}, [], piece=0, dominated=False),
                         {"D8.4"})
        run.plan = {"_single_stage": True}
        lines = [{"development_id": "D8.5", "text": "はい。"}]
        self.assertEqual(settlement.settle_ending_call(run, ["D8.5"], {"D8.5"}, lines, piece=0, dominated=False),
                         {"D8.5"})


if __name__ == "__main__":
    unittest.main()
