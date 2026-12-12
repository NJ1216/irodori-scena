"""Tag records with a one-reading syntax slip are repaired; anything still unclear is dropped (recorded outputs)."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import server.app  # noqa: F401  (registers the backend dependencies these modules read)
import json
import unittest
from pathlib import Path

from server.modules.llm_tag_policy import TagReport, apply_tag_records, parse_tag_records

# Trimmed from recorded LLM debug output of 2026-12-10/11 (AI direction, Voice Design, AI draft); see "record".
RECORDED = json.loads((Path(__file__).parent / "fixtures" / "tag-record-slips-recorded.json").read_text(encoding="utf-8"))


def applied(text: str, tags: str) -> tuple[str | None, TagReport]:
    report = TagReport()
    records = parse_tag_records(tags, report=report)
    return (apply_tag_records(text, records, report=report) if records else None), report


def tags_of(value: str) -> list[tuple[str, str, str, str]]:
    return [(record.kind, record.tag, record.target or record.placement, record.reason) for record in parse_tag_records(value)]


class RecordedSlipTests(unittest.TestCase):
    def test_recorded_records_are_repaired_or_still_dropped(self) -> None:
        for case in RECORDED:
            with self.subTest(record=case["record"], slip=case["slip"]):
                self.assertEqual(applied(case["text"], case["tags"])[0], case["expected"])


class SlipRuleTests(unittest.TestCase):
    def test_a_comma_tag_is_one_record_not_two(self) -> None:
        self.assertEqual(tags_of("calm, deadpan@line_start"), [("delivery", "calm, deadpan", "line_start", "")])

    def test_a_comma_only_splits_before_a_known_tag_with_its_own_target(self) -> None:
        self.assertEqual(tags_of("smug@ふふ,gentle@そう"), [("delivery", "smug", "ふふ", ""), ("delivery", "gentle", "そう", "")])
        self.assertEqual(tags_of("smug@ふふ、そう"), [("delivery", "smug", "ふふ、そう", "")])
        self.assertEqual(tags_of("smug@ふふ,<soft>@そう")[1], ("scope", "soft", "そう", ""))

    def test_a_trailing_speaker_alias_is_dropped_but_an_address_is_text(self) -> None:
        self.assertEqual(tags_of("smug@これ@B"), [("delivery", "smug", "これ", "")])
        self.assertEqual(tags_of("<emphasis>@info@AB")[0][2], "info@AB")
        self.assertEqual(applied("これはどう？", "smug@ない@B")[1].dropped, [("smug@ない", "anchor_missing")])

    def test_a_swap_needs_a_known_tag_on_the_right(self) -> None:
        self.assertEqual(tags_of("line_end@laughing"), [("event", "laughing", "line_end", "")])
        self.assertEqual(applied("ですね", "line_end@ですね")[1].dropped, [("line_end@ですね", "pattern")])

    def test_a_scope_name_without_brackets_needs_a_phrase_and_no_reason(self) -> None:
        self.assertEqual(tags_of("whisper@ここだけ"), [("scope", "whisper", "ここだけ", "")])
        self.assertEqual(tags_of("soft@ここだけ~柔らかく"), [("free", "soft", "ここだけ", "柔らかく")])
        self.assertEqual(tags_of("whisper@line_start"), [])

    def test_a_bare_delivery_tag_is_the_whole_line_and_other_bare_tags_stay_dropped(self) -> None:
        # Owner decision 2026-12-11: a delivery tag without a target means line start (the line's base delivery).
        self.assertEqual(tags_of("gentle"), [("delivery", "gentle", "line_start", "")])
        self.assertEqual(tags_of("delighted, bright"), [("delivery", "delighted, bright", "line_start", "")])
        report = TagReport()
        self.assertEqual(parse_tag_records("laughing;wobbly voice;calm@line_end", report=report), [])
        self.assertEqual([code for _, code in report.dropped], ["malformed", "malformed", "placement"])

    def test_a_truncated_joined_record_is_dropped_whole(self) -> None:
        report = TagReport()
        self.assertEqual(parse_tag_records("calm@line_start;smug@ふふ,gen", final_record_complete=False, report=report)[0].tag, "calm")
        self.assertEqual(report.dropped, [("smug@ふふ,gen", "truncated")])


if __name__ == "__main__":
    unittest.main()
