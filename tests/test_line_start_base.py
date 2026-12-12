"""A line-start delivery tag proposed by the AI becomes the line's base delivery (spec 10, decided 2026-12-10 JST)."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
from functools import partial
import unittest

from direction_fixtures import direction_request, direction_row
from server.modules.ai_direction import _performance_patch
from server.modules.base_delivery_proposals import BaseProposal, lift_line_start_delivery
from server.modules.direction_tags import directed_tags
from server.modules.llm_tag_policy import TagReport, parse_tag_records
from server.modules.tag_kinds import ALL_TAG_GROUPS

TEXT = "なになに？"


def _lift(proposal: str, current: object = None, base: BaseProposal | None = None, *, overwrite: bool = False):
    records = parse_tag_records(proposal)
    remaining, values = lift_line_start_delivery(records, current, base, overwrite=overwrite)
    return [f"{record.tag}@{record.placement}" for record in remaining], values


class LiftFunctionTests(unittest.TestCase):
    def test_an_empty_base_takes_the_first_line_start_delivery_tag(self) -> None:
        self.assertEqual(_lift("delighted@line_start;soft exhale@line_end"), (["soft exhale@line_end"], ["delighted"]))

    def test_a_comma_delivery_tag_counts_and_only_the_first_moves(self) -> None:
        remaining, values = _lift("delighted, bright@line_start;calm@line_start")
        self.assertEqual((remaining, values), (["calm@line_start"], ["delighted", "bright"]))

    def test_an_ai_base_or_a_kept_existing_base_leaves_the_tag(self) -> None:
        self.assertEqual(_lift("delighted@line_start", base=BaseProposal(("calm",)))[1], None)
        self.assertEqual(_lift("delighted@line_start", ["calm"])[1], None)

    def test_a_none_proposal_is_not_a_proposal(self) -> None:
        self.assertEqual(_lift("delighted@line_start", base=BaseProposal(None))[1], ["delighted"])

    def test_an_existing_base_is_kept_even_under_overwrite(self) -> None:
        self.assertIsNone(_lift("delighted@line_start", ["calm"])[1])

    def test_sound_scope_and_mid_line_tags_never_move(self) -> None:
        for proposal in ("soft exhale@line_start", "<whisper>@なに", "delighted@なに"):
            self.assertIsNone(_lift(proposal)[1], proposal)


class DirectedTagsTests(unittest.TestCase):
    def test_the_lifted_tag_is_not_inserted_and_siblings_stay(self) -> None:
        report = TagReport()
        text, base = directed_tags(TEXT, "delighted@line_start;soft exhale@line_end", overwrite=False, complete=True,
                                   report=report, lift_base=True)
        self.assertEqual((text, base, report.accepted), (TEXT + "[soft exhale]", ["delighted"], 2))

    def test_a_disabled_expression_kind_lifts_nothing(self) -> None:
        text, base = directed_tags(TEXT, "delighted@line_start;soft exhale@line_end", overwrite=False, complete=True,
                                   kinds=ALL_TAG_GROUPS - {"expression"}, lift_base=True)
        self.assertEqual((text, base), (TEXT + "[soft exhale]", None))


_request = partial(
    direction_request, model="m", cast_settings={"cast-a": {"tag_expressions": True}}, sound_tags=True, scope_tags=True
)
_row = partial(direction_row, text=TEXT)


class DirectionPatchTests(unittest.TestCase):
    def test_the_patch_carries_the_base_and_the_text_without_the_tag(self) -> None:
        patch = _performance_patch(_request(), _row(), {"tags": "delighted@line_start", "rate": "1.1"}, set())
        self.assertEqual((patch["baseDelivery"], patch.get("text"), patch["speechRate"]), (["delighted"], None, 1.1))

    def test_the_ai_base_wins(self) -> None:
        patch = _performance_patch(_request(), _row(), {"tags": "delighted@line_start", "base": "calm"}, set())
        self.assertEqual((patch["baseDelivery"], patch["text"]), (["calm"], "[delighted]" + TEXT))

    def test_null_none_empty_and_omitted_base_let_the_tag_move(self) -> None:
        for extra in ({"base": None}, {"base": "NONE"}, {"base": "none"}, {"base": ""}, {}):
            patch = _performance_patch(_request(), _row(), {"tags": "delighted@line_start", **extra}, set())
            self.assertEqual((patch["baseDelivery"], patch.get("text")), (["delighted"], None), extra)

    def test_a_kept_existing_base_leaves_the_tag_in_the_text(self) -> None:
        patch = _performance_patch(_request(), _row(baseDelivery=["calm"]), {"tags": "delighted@line_start"}, set())
        self.assertNotIn("baseDelivery", patch)
        self.assertEqual(patch["text"], "[delighted]" + TEXT)

    def test_a_disabled_expression_kind_keeps_everything_as_before(self) -> None:
        patch = _performance_patch(_request(tag_expressions=False, cast_settings={"cast-a": {"tag_expressions": False}}),
                                   _row(), {"tags": "delighted@line_start;soft exhale@line_end"}, set())
        self.assertNotIn("baseDelivery", patch)

    def test_none_with_overwrite_clears_the_base_so_the_tag_moves(self) -> None:
        for none in ("NONE", "none"):
            patch = _performance_patch(_request(overwrite_existing=True), _row(text="[calm]" + TEXT, baseDelivery=["calm"]),
                                       {"tags": "shy@line_start", "base": none}, set())
            self.assertEqual((patch["baseDelivery"], patch["text"]), (["shy"], TEXT), none)

    def test_none_without_overwrite_keeps_the_base_and_the_tag_stays(self) -> None:
        patch = _performance_patch(_request(), _row(baseDelivery=["calm"]), {"tags": "shy@line_start", "base": "NONE"}, set())
        self.assertNotIn("baseDelivery", patch)
        self.assertEqual(patch["text"], "[shy]" + TEXT)

    def test_null_or_omitted_base_with_overwrite_lets_the_tag_replace_the_base(self) -> None:
        # Owner decision 2026-12-11 (decisions/App-assembled LLM output formats.md, item 6): with no base field,
        # under 「既存の設定を上書きする」 the line-start tag replaces a stored base, as a written base did.
        for extra in ({"base": None}, {"base": ""}, {}):
            patch = _performance_patch(_request(overwrite_existing=True), _row(baseDelivery=["calm"]),
                                       {"tags": "shy@line_start", **extra}, set())
            self.assertEqual(patch["baseDelivery"], ["shy"], extra)
            self.assertNotIn("text", patch, extra)  # the tag moved, so the text is unchanged

    def test_null_or_omitted_base_without_overwrite_keeps_the_existing_base(self) -> None:
        for extra in ({"base": None}, {"base": ""}, {}):
            patch = _performance_patch(_request(), _row(baseDelivery=["calm"]), {"tags": "shy@line_start", **extra}, set())
            self.assertNotIn("baseDelivery", patch, extra)
            self.assertEqual(patch["text"], "[shy]" + TEXT, extra)

    def test_an_unusable_ai_base_is_no_proposal_so_overwrite_lets_the_tag_replace_the_base(self) -> None:
        report = TagReport()
        patch = _performance_patch(_request(overwrite_existing=True), _row(baseDelivery=["calm"]),
                                   {"tags": "shy@line_start", "base": "soft breathy giggle"}, set(), tag_report=report)
        self.assertEqual(patch["baseDelivery"], ["shy"])
        self.assertNotIn("text", patch)  # the tag moved, so the text is unchanged
        self.assertIn(("soft breathy giggle", "base_sound"), report.dropped)

    def test_an_unusable_ai_base_without_overwrite_keeps_the_existing_base_and_reports_the_drop(self) -> None:
        report = TagReport()
        patch = _performance_patch(_request(), _row(baseDelivery=["calm"]),
                                   {"tags": "shy@line_start", "base": "soft breathy giggle"}, set(), tag_report=report)
        self.assertNotIn("baseDelivery", patch)
        self.assertEqual(patch["text"], "[shy]" + TEXT)
        self.assertIn(("soft breathy giggle", "base_sound"), report.dropped)

    def test_an_unusable_ai_base_with_no_existing_base_lets_the_tag_move(self) -> None:
        report = TagReport()
        patch = _performance_patch(_request(), _row(), {"tags": "shy@line_start", "base": "soft breathy giggle"}, set(), tag_report=report)
        self.assertEqual(patch["baseDelivery"], ["shy"])
        self.assertIn(("soft breathy giggle", "base_sound"), report.dropped)

    def test_overwrite_clears_old_text_tags_when_the_tag_moves(self) -> None:
        patch = _performance_patch(_request(overwrite_existing=True), _row(text="[calm]" + TEXT), {"tags": "shy@line_start"}, set())
        self.assertEqual((patch["baseDelivery"], patch["text"]), (["shy"], TEXT))


if __name__ == "__main__":
    unittest.main()
