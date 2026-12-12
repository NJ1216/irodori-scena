from __future__ import annotations

import scena_test_isolation  # noqa: F401
import server.app  # noqa: F401  (registers the backend dependencies these modules read)
import random
import unittest

from server.modules.llm_tag_policy import (
    TagReport,
    apply_tag_records,
    llm_prose,
    parse_tag_records,
    strip_tag_markup,
)


def run(source: str, raw: str, *, complete: bool = True) -> tuple[str | None, TagReport]:
    report = TagReport()
    records = parse_tag_records(raw, final_record_complete=complete, report=report)
    return apply_tag_records(source, records, report=report), report


def codes(report: TagReport) -> list[str]:
    return [code for _, code in report.dropped]


class ParseTests(unittest.TestCase):
    def test_none_and_empty(self) -> None:
        for value in ("NONE", "none", "", "  ", None, 3, []):
            self.assertEqual(parse_tag_records(value), [])

    def test_normalisation_and_classification(self) -> None:
        report = TagReport()
        records = parse_tag_records("[Calm]@line_start; <Whisper>@ねえ; [Soft Voice ]@line_end~gentle  air", report=report)
        self.assertEqual([(r.kind, r.tag) for r in records], [("delivery", "calm"), ("scope", "whisper"), ("free", "soft voice")])
        self.assertEqual(records[2].reason, "gentle  air")
        self.assertEqual(report.proposed, 3)

    def test_event_kind_and_occurrence(self) -> None:
        (record,) = parse_tag_records("pause@はい#2")
        self.assertEqual((record.kind, record.placement, record.target, record.occurrence), ("event", "before_phrase", "はい", 2))

    def test_malformed_items_between_valid_keep_siblings(self) -> None:
        report = TagReport()
        records = parse_tag_records("calm@line_start; laughing; @x; ;; []@x; pause@line_end", report=report)
        self.assertEqual([r.tag for r in records], ["calm", "pause"])
        self.assertEqual(report.proposed, 5)
        # A bare sound tag stays malformed; a bare delivery tag means line start (2026-12-11, test_tag_record_slips.py).
        self.assertEqual(codes(report), ["malformed", "malformed", "malformed"])

    def test_bad_tags_are_dropped_individually(self) -> None:
        report = TagReport()
        records = parse_tag_records(
            "[ささやき]@x; <shout>@x; " + "a" * 81 + "@x~r; soft moan@x~r; 1abc@x~r; calm@line_start", report=report
        )
        self.assertEqual([r.tag for r in records], ["calm"])
        self.assertEqual(codes(report), ["non_ascii", "unknown_scope", "pattern", "excluded_word", "pattern"])

    def test_inflected_excluded_words_are_dropped_too(self) -> None:
        report = TagReport()
        tags = ["soft moans", "kisses", "licks", "whimpering", "kissed", "slurping", "orgasms", "climaxes", "moaned softly"]
        records = parse_tag_records("; ".join(f"{tag}@line_end~r" for tag in tags), report=report)
        self.assertEqual(records, [])
        self.assertEqual(codes(report), ["excluded_word"] * len(tags))

    def test_ordinary_free_tags_survive_the_stemming(self) -> None:
        tags = ["dry cackle", "soft chuckle", "wry tone", "sighing", "nervous laughter", "kind voice", "mess", "singer hum"]
        records = parse_tag_records("; ".join(f"{tag}@line_end~r" for tag in tags))
        self.assertEqual([r.tag for r in records], tags)

    def test_free_tag_reason(self) -> None:
        report = TagReport()
        records = parse_tag_records("dry cackle@line_end; wry tone@line_end~dry mood", report=report)
        self.assertEqual([(r.tag, r.reason) for r in records], [("wry tone", "dry mood")])
        self.assertEqual(codes(report), ["free_no_reason"])

    def test_free_tag_equal_to_palette_needs_no_reason(self) -> None:
        (record,) = parse_tag_records("calm@line_start")
        self.assertEqual(record.kind, "delivery")

    def test_placement_rules(self) -> None:
        report = TagReport()
        records = parse_tag_records("calm@line_end; <slow>@line_start; <slow>@line_end; pause@line_end", report=report)
        self.assertEqual([r.tag for r in records], ["pause"])
        self.assertEqual(codes(report), ["placement"] * 3)

    def test_emoji_record_dropped(self) -> None:
        report = TagReport()
        self.assertEqual(parse_tag_records("calm@はい😊; pause@はい", report=report)[0].tag, "pause")
        self.assertEqual(codes(report), ["emoji"])

    def test_truncated_last_item(self) -> None:
        report = TagReport()
        records = parse_tag_records("calm@line_start; pause@はい", final_record_complete=False, report=report)
        self.assertEqual([r.tag for r in records], ["calm"])
        self.assertEqual(codes(report), ["truncated"])


class ApplyTests(unittest.TestCase):
    def test_line_start_delivery(self) -> None:
        text, report = run("おはよう。", "calm@line_start")
        self.assertEqual(text, "[calm]おはよう。")
        self.assertEqual((report.proposed, report.accepted), (1, 1))

    def test_event_before_phrase_and_line_end(self) -> None:
        text, report = run("はい、行きます。", "pause@行きます; laughing@line_end")
        self.assertEqual(text, "はい、[pause]行きます。[laughing]")
        self.assertEqual(report.accepted, 2)

    def test_scope_around_phrase(self) -> None:
        text, report = run("ねえ、ひみつだよ。", "<whisper>@ひみつだよ")
        self.assertEqual(text, "ねえ、<whisper>ひみつだよ</whisper>。")
        self.assertEqual((report.proposed, report.accepted, report.dropped), (1, 1, []))

    def test_occurrence(self) -> None:
        text, _ = run("はいはい", "pause@はい#2")
        self.assertEqual(text, "はい[pause]はい")
        text, report = run("はいはい", "pause@はい#3")
        self.assertIsNone(text)
        self.assertEqual(codes(report), ["anchor_missing"])

    def test_punctuation_width_anchor(self) -> None:
        text, _ = run("はい、行く。", "pause@はい,行く.")
        self.assertEqual(text, "[pause]はい、行く。")

    def test_missing_anchor_drops_only_that_record(self) -> None:
        text, report = run("おはよう。", "calm@line_start; pause@ないよ; laughing@line_end")
        self.assertEqual(text, "[calm]おはよう。[laughing]")
        self.assertEqual((report.proposed, report.accepted), (3, 2))
        self.assertEqual(codes(report), ["anchor_missing"])

    def test_cut_mid_anchor_at_end(self) -> None:
        text, report = run("おはよう。", "calm@line_start; <whisper>@ないし")
        self.assertEqual(text, "[calm]おはよう。")
        self.assertEqual((report.proposed, report.accepted, codes(report)), (2, 1, ["anchor_missing"]))

    def test_truncated_last_record_dropped(self) -> None:
        text, _ = run("おはよう。", "calm@line_start; pause@おはよう", complete=False)
        self.assertEqual(text, "[calm]おはよう。")

    def test_anchor_inside_existing_markup_is_missing(self) -> None:
        for source, anchor in (("[pause]はい", "pause"), ("<soft>はい</soft>", "soft")):
            text, report = run(source, f"calm@{anchor}")
            self.assertIsNone(text, source)
            self.assertEqual(codes(report), ["anchor_missing"])

    def test_words_enclosed_by_a_scope_marker_are_ordinary_text(self) -> None:
        text, _ = run("<soft>はい</soft>ね", "calm@はい")
        self.assertEqual(text, "<soft>[calm]はい</soft>ね")

    def test_occurrence_counts_only_visible_text(self) -> None:
        text, _ = run("[pause]、pause", "calm@pause")
        self.assertEqual(text, "[pause]、[calm]pause")
        text, _ = run("[pause]、pause", "calm@pause#2")
        self.assertIsNone(text)

    def test_bad_occurrence_numbers_drop_only_that_record(self) -> None:
        for bad in ("はい#²", "はい#" + "9" * 5000, "はい#00000", "はい#０"):
            report = TagReport()
            records = parse_tag_records(f"pause@{bad}; calm@line_start", report=report)
            self.assertEqual([r.tag for r in records], ["calm"], bad)
            self.assertEqual(codes(report), ["malformed"], bad)
        (record,) = parse_tag_records("pause@#tag")
        self.assertEqual(record.target, "#tag")

    def test_existing_markup_counts_for_nesting_and_duplicates(self) -> None:
        text, report = run("<soft>あい</soft>う", "<soft>@あい")
        self.assertIsNone(text)
        self.assertEqual(codes(report), ["nesting"])
        text, report = run("[calm]はい", "calm@line_start")
        self.assertIsNone(text)
        self.assertEqual(codes(report), ["duplicate"])
        text, report = run("[calm][shy]はい", "gentle@line_start; pause@line_start")
        self.assertEqual(text, "[gentle][pause][calm][shy]はい")  # existing tags no longer use up a cap
        self.assertEqual(codes(report), [])
        text, report = run("<soft>あいう</soft>え", "<slow>@いうえ")
        self.assertIsNone(text)
        self.assertEqual(codes(report), ["anchor_missing"])  # a phrase cannot span an existing marker

    def test_pace_scope_ignores_punctuation_when_judging_whole_line(self) -> None:
        for source, phrase in (
            ("ゆっくり話す。", "ゆっくり話す"),
            ("ゆっくり話す！？", "ゆっくり話す"),
            ("ゆっくり話す…", "ゆっくり話す"),
            ("ゆっくり話す.", "ゆっくり話す"),
            ("「ゆっくり話す」", "ゆっくり話す"),
        ):
            text, report = run(source, f"<slow>@{phrase}")
            self.assertIsNone(text, source)
            self.assertEqual(codes(report), ["whole_line_pace"], source)
        text, _ = run("ゆっくり話す。", "<slow>@ゆっくり")
        self.assertEqual(text, "<slow>ゆっくり</slow>話す。")

    def test_scopes_have_no_per_line_cap_but_keep_their_structure_rules(self) -> None:
        raw = ("<whisper>@内緒; <soft>@大丈夫; <fast>@急いで; <emphasis>@本当; <stress>@今; "
               "<soft>@丈夫; <slow>@の話、大丈; <fast>@内緒の話、大丈夫、急いで、本当に今だよ")
        text, report = run("内緒の話、大丈夫、急いで、本当に今だよ", raw)
        self.assertEqual(text, "<whisper>内緒</whisper>の話、<soft>大丈夫</soft>、<fast>急いで</fast>、"
                               "<emphasis>本当</emphasis>に<stress>今</stress>だよ")
        self.assertEqual(codes(report), ["nesting", "crossing", "whole_line_pace"])
        self.assertEqual(report.accepted, 5)
        # 話速 still adds its whole-line pace around many author scopes, except when the same pace scope is inside.
        from server.modules.v5_pace import with_pace_scope
        self.assertEqual(with_pace_scope(text, 0.7), f"<slow>{text}</slow>")
        self.assertEqual(with_pace_scope(text, 1.6), text)

    def test_no_kind_has_a_per_line_cap(self) -> None:
        text, report = run("あいう", "calm@line_start; gentle@line_start; shy@line_start")
        self.assertEqual(text, "[calm][gentle][shy]あいう")
        self.assertEqual(codes(report), [])
        text, report = run("あいう", "throat clear@あ; pause@い; laughing@line_end; brief pause@う")
        self.assertEqual(text, "[throat clear]あ[pause]い[brief pause]う[laughing]")
        text, report = run("あいう", "wry tone@あ~r1; odd mood@い~r2; dry air@う~r3")
        self.assertEqual(text, "[wry tone]あ[odd mood]い[dry air]う")
        self.assertEqual(report.free_tags, [("wry tone", "r1"), ("odd mood", "r2"), ("dry air", "r3")])
        # Free-tag validation still drops the bad record alone.
        text, report = run("あいう", "wry tone@あ~r1; odd mood@い; kissing@う~r3")
        self.assertEqual(text, "[wry tone]あいう")
        self.assertEqual(codes(report), ["free_no_reason", "excluded_word"])

    def test_crossing_scopes_later_dropped(self) -> None:
        text, report = run("あいうえお", "<soft>@あいう; <slow>@いうえ")
        self.assertEqual(text, "<soft>あいう</soft>えお")
        self.assertEqual(codes(report), ["crossing"])

    def test_same_scope_nesting_dropped_but_other_nesting_ok(self) -> None:
        text, report = run("あいうえお", "<whisper>@あいうえ; <whisper>@いう")
        self.assertEqual(text, "<whisper>あいうえ</whisper>お")
        self.assertEqual(codes(report), ["nesting"])
        text, _ = run("あいうえお", "<whisper>@あいうえ; <slow>@いう")
        self.assertEqual(text, "<whisper>あ<slow>いう</slow>え</whisper>お")

    def test_whole_line_pace_dropped_phrase_kept(self) -> None:
        text, report = run("ゆっくり話す。", "<slow>@ゆっくり話す。")
        self.assertIsNone(text)
        self.assertEqual(codes(report), ["whole_line_pace"])
        text, _ = run("ゆっくり話す。", "<slow>@ゆっくり")
        self.assertEqual(text, "<slow>ゆっくり</slow>話す。")

    def test_duplicate_once(self) -> None:
        text, report = run("あい", "calm@line_start; calm@line_start; pause@あ; pause@あ")
        self.assertEqual(text, "[calm][pause]あい")
        self.assertEqual(codes(report), ["duplicate", "duplicate"])

    def test_foreign_emoji_untouched(self) -> None:
        text, report = run("😊はい🐢です", "calm@line_start; pause@です")
        self.assertEqual(text, "[calm]😊はい🐢[pause]です")
        self.assertEqual((report.proposed, report.accepted), (2, 2))

    def test_insertion_order_at_one_position(self) -> None:
        text, report = run("あいうえ", "<whisper>@あい; <slow>@あいう; calm@あ")
        self.assertEqual(text, "[calm]<slow><whisper>あい</whisper>う</slow>え")
        self.assertEqual((report.proposed, report.accepted), (3, 3))
        text, report = run("あいう", "<whisper>@あい; <slow>@あい")
        self.assertEqual(text, "<whisper><slow>あい</slow></whisper>う")
        self.assertEqual(report.accepted, 2)

    def test_closing_before_tag_before_opening(self) -> None:
        text, _ = run("あいう", "<soft>@あ; pause@い; <slow>@い")
        self.assertEqual(text, "<soft>あ</soft>[pause]<slow>い</slow>う")

    def test_nothing_applied_returns_none(self) -> None:
        self.assertIsNone(apply_tag_records("あ", []))
        text, report = run("あ", "calm@い")
        self.assertIsNone(text)
        self.assertEqual(report.accepted, 0)

    def test_every_reject_path_keeps_siblings(self) -> None:
        rejects = ["calm@line_end", "[ささやき]@あ", "<shout>@あ", "x@あ", "soft moan@あ~r", "wry@あ", "calm@ない", "<soft>@line_start"]
        for bad in rejects:
            text, report = run("あいう", f"{bad}; pause@い")
            self.assertEqual(text, "あ[pause]いう", bad)
            self.assertEqual(report.accepted, 1, bad)


class MarkupTests(unittest.TestCase):
    def test_strip_keeps_scope_words(self) -> None:
        self.assertEqual(strip_tag_markup("[calm]あ<whisper>い</whisper>[x y]う"), "あいう")

    def test_llm_prose_both_generations(self) -> None:
        text = "[calm]<slow>あ</slow>😊い"
        self.assertEqual(llm_prose(text, "emoji"), "あ😊い")
        self.assertEqual(llm_prose(text, "tags"), "あい")
        self.assertEqual(llm_prose("[ささやき]あ", "emoji"), "[ささやき]あ")

    def test_apply_then_strip_restores_source(self) -> None:
        rng = random.Random(7)
        words = ["あ", "いう", "えお", "、", "かき"]
        tags = ["calm", "pause", "<whisper>", "<slow>", "<soft>", "wry tone", "laughing"]
        applied = 0
        for _ in range(300):
            source = "".join(rng.choice(words) for _ in range(rng.randint(1, 8)))
            base = f"<emphasis>{source}</emphasis>" if rng.random() < 0.5 else source
            items = [self.random_item(rng, words, tags) for _ in range(rng.randint(1, 6))]
            text, _ = run(base, "; ".join(items))
            applied += text is not None
            if text is not None:
                self.assertEqual(strip_tag_markup(text), strip_tag_markup(base))
        self.assertGreater(applied, 100)

    @staticmethod
    def random_item(rng: random.Random, words: list[str], tags: list[str]) -> str:
        target = rng.choice(["line_start", "line_end", f"{rng.choice(words)}#{rng.randint(1, 3)}"])
        tag = rng.choice(tags)
        return f"{tag}@{target}" + ("~r" if tag == "wry tone" else "")


class VariantTagTests(unittest.TestCase):
    def test_a_variant_tag_is_a_delivery_not_a_free_tag(self) -> None:
        report = TagReport()
        records = parse_tag_records("[angry, forceful]@line_start", report=report)
        self.assertEqual([(record.kind, record.tag) for record in records], [("delivery", "angry, forceful")])
        self.assertEqual(report.free_tags, [])


if __name__ == "__main__":
    unittest.main()
