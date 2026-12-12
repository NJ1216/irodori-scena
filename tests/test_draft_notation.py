from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

from server.app import normalize_draft_notation_locally


def chapters(text: str) -> list[dict]:
    return [{"chapter": {"title": "一章"}, "dialogue": {"lines": [{"line_id": "C001L001", "character_id": "cinnamon", "text": text}]}, "spoken": len(text), "discarded_duplicates": 0}]


class DraftNotationTests(unittest.TestCase):
    def test_safe_simplified_glyphs_are_local_and_quotes_are_protected(self) -> None:
        source = chapters("纱良は帰还した。『纱』は台詞の引用です。")
        result = normalize_draft_notation_locally(source)
        self.assertEqual(result[0]["dialogue"]["lines"][0]["text"], "紗良は帰還した。『纱』は台詞の引用です。")
