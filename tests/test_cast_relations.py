import scena_test_isolation  # noqa: F401
import server.app  # noqa: F401  (registers the backend dependencies these modules read)
import unittest

from server.modules.character_profiles import normalized_cast_relations
from server.modules.draft_cast_context import draft_cast_context


class CastRelationsTest(unittest.TestCase):
    def test_normalized_cast_relations_migrates_legacy_values_without_loss(self) -> None:
        legacy = "家がお隣で、昔から互いの秘密を知っている。"
        self.assertEqual(normalized_cast_relations({"a": legacy, "b": {"note": legacy}}), {
            "a": {"relationship": legacy},
            "b": {"relationship": legacy},
        })


    def test_normalized_cast_relations_keeps_subfields_and_limits_them(self) -> None:
        self.assertEqual(normalized_cast_relations({
            " target ": {"address": " あ ", "relationship": " い "},
            "blank": {"address": "  ", "relationship": ""},
            "long": {"address": "呼" * 200, "relationship": "関" * 1300},
        }), {
            "target": {"address": "あ", "relationship": "い"},
            "long": {"address": "呼" * 160, "relationship": "関" * 1200},
        })


    def test_draft_context_separates_address_and_relationship_and_filters_targets(self) -> None:
        characters = [
            {"id": "a", "name": "彩", "profileDetails": {"castRelations": {
                "b": {"address": "リリ", "relationship": "幼なじみで、強がりを見抜く。"},
                "outside": {"address": "先生", "relationship": "恩師"},
            }}},
            {"id": "b", "name": "莉里", "profileDetails": {}},
        ]
        context = draft_cast_context(characters, cast_alias_by_id={"a": "A", "b": "B"})
        self.assertEqual(context[0]["relations"], [{
            "target": "B", "name": "莉里", "address": "リリ",
            "relationship": "幼なじみで、強がりを見抜く。",
        }])
        self.assertEqual(context[1]["relations"], [])
