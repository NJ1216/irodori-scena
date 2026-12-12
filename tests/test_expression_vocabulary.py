from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path

from server.modules import expression_vocabulary as vocabulary

CATALOG = Path(__file__).parents[1] / "server" / "catalogs" / "expression-tags.json"
CASES = Path(__file__).parent / "fixtures" / "tag-parts-cases.json"


def catalog_entries() -> list[dict]:
    return json.loads(CATALOG.read_text(encoding="utf-8"))["entries"]


class ExpressionVocabularyTests(unittest.TestCase):
    def test_counts_and_unique_tags(self) -> None:
        entries = catalog_entries()
        kinds = [entry["kind"] for entry in entries]
        self.assertEqual((kinds.count("delivery"), kinds.count("sound"), kinds.count("scope")), (33, 15, 7))
        variants = [variant for entry in entries for variant in entry.get("variants", [])]
        self.assertEqual(len(variants), 10)
        tags = [entry["tag"] for entry in entries] + [variant["tag"] for variant in variants]
        self.assertEqual(len(tags), len(set(tags)))
        palette_kinds = list(vocabulary.PALETTE_TAGS.values())
        self.assertEqual((palette_kinds.count("delivery"), palette_kinds.count("sound")), (43, 15))
        self.assertEqual(len(vocabulary.PALETTE_LABELS), 58)

    def test_variants_belong_to_delivery_items_and_labels_are_unique_per_kind(self) -> None:
        entries = catalog_entries()
        for entry in entries:
            if entry["kind"] != "delivery":
                self.assertNotIn("variants", entry, entry["tag"])
        for kind in ("delivery", "sound", "scope"):
            labels = [entry["label"] for entry in entries if entry["kind"] == kind]
            labels += [variant["label"] for entry in entries if entry["kind"] == kind for variant in entry.get("variants", [])]
            self.assertEqual(len(labels), len(set(labels)), kind)

    def test_variants_follow_their_item_in_the_vocabulary(self) -> None:
        self.assertEqual(vocabulary.VARIANTS["cheerful"], ("cheerful, animated", "upbeat", "lively", "enthusiastic"))
        self.assertEqual(vocabulary.VARIANTS["deadpan"], ("flat monotone",))
        self.assertNotIn("calm", vocabulary.VARIANTS)
        order = list(vocabulary.DELIVERY_VOCABULARY)
        self.assertEqual(order[order.index("cheerful") + 1 : order.index("cheerful") + 5], list(vocabulary.VARIANTS["cheerful"]))
        self.assertEqual(order[-5:], ["calm, measured narration", "calm narrative tone", "serious, composed narrative tone", "deadpan", "flat monotone"])
        self.assertEqual(vocabulary.PALETTE_TAGS["flat monotone"], "delivery")

    def test_the_narration_row_is_last_among_delivery_items(self) -> None:
        items = [entry for entry in catalog_entries() if entry["kind"] == "delivery"]
        self.assertEqual([entry["tag"] for entry in items[-2:]], ["calm, measured narration", "deadpan"])
        self.assertEqual({entry["family"] for entry in items[-2:]}, {"語り"})

    def test_scope_tags_keep_order(self) -> None:
        self.assertEqual(vocabulary.SCOPE_TAGS, ("whisper", "soft", "slow", "fast", "forceful", "emphasis", "stress"))

    def test_every_palette_tag_matches_the_free_tag_pattern(self) -> None:
        for tag in vocabulary.PALETTE_TAGS:
            self.assertRegex(tag, vocabulary.FREE_TAG_PATTERN)

    def test_no_palette_tag_contains_an_excluded_word(self) -> None:
        for tag in vocabulary.PALETTE_TAGS:
            self.assertFalse(set(tag.split()) & vocabulary.EXCLUDED_WORDS, tag)
            for word in vocabulary.EXCLUDED_WORDS:
                self.assertNotIn(word, tag)

    def test_labels_are_japanese_text_per_tag(self) -> None:
        self.assertEqual(vocabulary.PALETTE_LABELS["calm"], "落ち着いて")
        self.assertEqual(vocabulary.PALETTE_LABELS["cheerful"], "楽しく")
        self.assertEqual(vocabulary.PALETTE_LABELS["angry, forceful"], "激しく怒って")
        self.assertEqual(vocabulary.PALETTE_TAGS["soft breathy sigh"], "sound")

    def test_split_tag_parts_matches_the_shared_cases(self) -> None:
        for case in json.loads(CASES.read_text(encoding="utf-8")):
            expected = [(tag, kind) for tag, kind in case["parts"]]
            self.assertEqual(vocabulary.split_tag_parts(case["tag"]), expected, case["tag"])


if __name__ == "__main__":
    unittest.main()
