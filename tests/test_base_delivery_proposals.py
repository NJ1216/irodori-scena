from __future__ import annotations

import scena_test_isolation  # noqa: F401
from functools import partial
import server.app  # noqa: F401  (registers the backend dependencies these modules read)
import json
import unittest

from direction_fixtures import direction_request, direction_row
from server.modules.ai_direction_prompt import build_direction_prompt
from server.modules.base_delivery_proposals import BASE_CAP, BaseProposal, base_delivery_patch, base_delivery_rules, parse_base_proposal
from server.draft_protocol import parse_dialogue_protocol
from server.modules.direction_fields import parse_direction_values, recover_leaked_json_direction, validated_direction_patch
from server.modules.draft_tag_lines import finish_tag_lines
from server.modules.expression_vocabulary import PALETTE_TAGS
from server.modules.llm_tag_policy import TagReport, apply_tag_records, parse_tag_records


class ParseBaseProposalTests(unittest.TestCase):
    def test_a_variant_with_a_comma_is_one_value(self) -> None:
        self.assertEqual(parse_base_proposal("calm, measured narration"), BaseProposal(("calm, measured narration",)))
        self.assertEqual(parse_base_proposal("cheerful, animated"), BaseProposal(("cheerful, animated",)))

    def test_an_item_and_a_variant_make_two_values(self) -> None:
        self.assertEqual(parse_base_proposal("calm, measured narration, deadpan"), BaseProposal(("calm, measured narration", "deadpan")))

    def test_brackets_and_case_are_normalised(self) -> None:
        self.assertEqual(parse_base_proposal("[Calm, Deadpan]"), BaseProposal(("calm", "deadpan")))
        self.assertEqual(parse_base_proposal("  CALM  ,  deadpan "), BaseProposal(("calm", "deadpan")))

    def test_an_unknown_part_is_dropped_and_its_sibling_kept(self) -> None:
        report = TagReport()
        self.assertEqual(parse_base_proposal("calm, foo", report=report), BaseProposal(("calm",)))
        self.assertEqual(report.dropped, [("foo", "base_unknown")])

    def test_a_sound_part_and_a_non_ascii_part_are_dropped_with_their_codes(self) -> None:
        sound = next(tag for tag, kind in PALETTE_TAGS.items() if kind == "sound" and "," not in tag)
        report = TagReport()
        self.assertEqual(parse_base_proposal(f"calm, {sound}, 怒って", report=report), BaseProposal(("calm",)))
        self.assertEqual(report.dropped, [(sound, "base_sound"), ("怒って", "non_ascii")])

    def test_nothing_usable_is_none(self) -> None:
        for value in ("soft breathy giggle", "怒って", "", "  ", "[]", "foo, bar", None, 3, ["calm"]):
            self.assertIsNone(parse_base_proposal(value), value)

    def test_none_words_mean_an_explicit_unspecified(self) -> None:
        for value in ("none", "NONE", "None", "指定なし", "[none]"):
            self.assertEqual(parse_base_proposal(value), BaseProposal(None), value)

    def test_duplicates_collapse_and_the_cap_keeps_the_first_two(self) -> None:
        self.assertEqual(BASE_CAP, 2)
        self.assertEqual(parse_base_proposal("calm, calm, deadpan"), BaseProposal(("calm", "deadpan")))
        report = TagReport()
        self.assertEqual(parse_base_proposal("calm, deadpan, shy", report=report), BaseProposal(("calm", "deadpan")))
        self.assertEqual(report.dropped, [("shy", "cap")])


class BaseDeliveryPatchTests(unittest.TestCase):
    def test_a_missing_or_unusable_proposal_changes_nothing(self) -> None:
        self.assertEqual(base_delivery_patch(["calm"], None, overwrite=True), {})
        self.assertEqual(base_delivery_patch(None, None, overwrite=True), {})

    def test_an_unset_line_takes_the_proposal_with_or_without_overwrite(self) -> None:
        for overwrite in (False, True):
            self.assertEqual(base_delivery_patch(None, BaseProposal(("calm",)), overwrite=overwrite), {"baseDelivery": ["calm"]})

    def test_a_set_line_changes_only_under_overwrite(self) -> None:
        proposal = BaseProposal(("deadpan",))
        self.assertEqual(base_delivery_patch(["calm"], proposal, overwrite=False), {})
        self.assertEqual(base_delivery_patch(["calm"], proposal, overwrite=True), {"baseDelivery": ["deadpan"]})

    def test_an_equal_proposal_is_no_change(self) -> None:
        self.assertEqual(base_delivery_patch(["calm"], BaseProposal(("calm",)), overwrite=True), {})

    def test_none_clears_only_under_overwrite_and_only_when_set(self) -> None:
        self.assertEqual(base_delivery_patch(["calm"], BaseProposal(None), overwrite=True), {"baseDelivery": []})
        self.assertEqual(base_delivery_patch(["calm"], BaseProposal(None), overwrite=False), {})
        self.assertEqual(base_delivery_patch(None, BaseProposal(None), overwrite=True), {})

    def test_a_broken_stored_value_counts_as_unset(self) -> None:
        self.assertEqual(base_delivery_patch("calm", BaseProposal(("calm",)), overwrite=False), {"baseDelivery": ["calm"]})


class DeliveryCommaTagTests(unittest.TestCase):
    def test_a_comma_tag_of_delivery_parts_is_a_delivery_tag_not_a_free_tag(self) -> None:
        report = TagReport()
        records = parse_tag_records("calm, deadpan@line_start", report=report)
        self.assertEqual([(record.kind, record.tag) for record in records], [("delivery", "calm, deadpan")])
        self.assertEqual(apply_tag_records("おはよう。", records, report=report), "[calm, deadpan]おはよう。")
        self.assertEqual(report.free_tags, [])

    def test_a_delivery_comma_tag_follows_the_delivery_rules(self) -> None:
        report = TagReport()
        records = parse_tag_records("calm, deadpan@line_end", report=report)
        self.assertEqual(records, [])
        self.assertEqual(report.dropped, [("calm, deadpan@line_end", "placement")])

    def test_a_comma_tag_with_an_unknown_or_sound_part_stays_free(self) -> None:
        sound = next(tag for tag, kind in PALETTE_TAGS.items() if kind == "sound" and "," not in tag)
        for tag in ("calm, foo", f"calm, {sound}"):
            records = parse_tag_records(f"{tag}@line_start~理由", report=TagReport())
            self.assertEqual([(record.kind, record.tag) for record in records], [("free", tag)])


_request = partial(direction_request, cast_settings={"cast-a": {"tag_expressions": True}})
_row = partial(direction_row, tag_allowed=True)


class BasePromptTests(unittest.TestCase):
    def test_rules_ask_for_a_line_start_tag_and_no_base_field(self) -> None:
        # 2026-12-11 (owner): the base is written as a line-start delivery tag; the candidates are in the delivery rule.
        rules = base_delivery_rules()
        self.assertIn("calm, deadpan@line_start", rules)
        self.assertNotIn("base=", rules)

    def test_a_tags_prompt_lists_the_fields_without_base_and_the_current_base(self) -> None:
        system, user = build_direction_prompt(_request(), [_row(baseDelivery=["calm", "deadpan"])], [], [], [])
        self.assertIn("tags, rate, gap, direction", system)
        self.assertNotIn("tags, base", system)
        self.assertIn("cheerful, animated", system)
        self.assertIn("既存base=calm, deadpan", json.dumps(user, ensure_ascii=False))

    def test_the_vocabulary_stays_out_when_no_cast_has_tags(self) -> None:
        system, _ = build_direction_prompt(_request(), [_row(tag_allowed=False)], [], [], [])
        self.assertNotIn("base=", system)

    def test_a_v41_prompt_names_no_base(self) -> None:
        request = _request(expression_control="emoji", emoji_expressions=True, cast_settings={})
        system, user = build_direction_prompt(request, [{**_row(), "emoji_allowed": True}], [], [], [])
        self.assertNotIn("base", system + json.dumps(user, ensure_ascii=False))


class ParseDirectionValuesTests(unittest.TestCase):
    def test_base_is_a_field_of_its_own_and_does_not_leak_into_its_neighbours(self) -> None:
        values = parse_direction_values(["tags=calm@line_start|base=calm, deadpan|rate=1.1|direction=静かに"], tags=True)
        self.assertEqual(values, {"tags": "calm@line_start", "base": "calm, deadpan", "rate": "1.1", "direction": "静かに"})

    def test_a_v41_job_ignores_the_base_field(self) -> None:
        request = _request(expression_control="emoji", emoji_expressions=True, cast_settings={})
        patch = validated_direction_patch(request, _row(), {"base": "calm", "rate": "1.1"}, set(), character_id="cast-a")
        self.assertEqual(patch, {"speechRate": 1.1})


class V41ParsingUnchangedTests(unittest.TestCase):
    """A v4.1 job never knows `base`: its parsers give what they gave before the base delivery existed."""

    def test_a_base_item_stays_inside_the_neighbouring_value_on_a_v41_parse(self) -> None:
        self.assertEqual(parse_direction_values(["direction=静かに|base=calm"]), {"direction": "静かに|base=calm"})
        self.assertEqual(parse_direction_values(["emoji=NONE;base=calm|rate=1.1"]), {"emoji": "NONE;base=calm", "rate": "1.1"})
        self.assertEqual(parse_direction_values(["direction=静かに|base=calm"], tags=True), {"direction": "静かに", "base": "calm"})

    def test_a_leaked_base_key_is_not_a_second_json_key_on_v41(self) -> None:
        text = 'こんにちは。", "base": "calm", "rate": "1.1"'
        self.assertEqual(recover_leaked_json_direction(text, {}), (text, {}))
        cleaned, values = recover_leaked_json_direction(text, {}, tags=True)
        self.assertEqual((cleaned, values), ("こんにちは。", {"base": "calm", "rate": "1.1"}))

    def test_a_v41_dialogue_response_cut_at_a_key_prefix_is_read_as_before(self) -> None:
        for raw in ("A|おはよう。||emoji=NONE|rate=1.1|b", "A|おはよう。||emoji=NONE|rate=1.1|ba", "A|おはよう。||emoji=NONE|rate=1.1|base=ca"):
            parsed = parse_dialogue_protocol(raw, allowed_speakers={"A"}, speaker_aliases={"A": "A"}, expression_control="emoji")
            before = json.dumps(parsed, ensure_ascii=False, sort_keys=True)
            finish_tag_lines(parsed, raw, "emoji")
            self.assertEqual(json.dumps(parsed, ensure_ascii=False, sort_keys=True), before)
            values = parsed["lines"][0]["integrated_direction"]
            self.assertEqual(values["emoji"], "NONE")
            self.assertTrue(values["rate"].startswith("1.1"))
            self.assertNotIn("base", values)


if __name__ == "__main__":
    unittest.main()
