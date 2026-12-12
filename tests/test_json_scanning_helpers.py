from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

import server.app  # noqa: F401
from server.modules.draft_validation import extract_complete_draft_json, extract_json
from server.modules.json_scanning import (
    fenced_candidates, iter_json_objects, loads_or_none, whole_fence_content,
)


FENCE = "```"


class JsonScanningHelperTests(unittest.TestCase):
    def test_loads_or_none_returns_none_for_non_json(self) -> None:
        self.assertEqual(loads_or_none('{"a": 1}'), {"a": 1})
        self.assertIsNone(loads_or_none("not json"))
        self.assertIsNone(loads_or_none(None))

    def test_whole_fence_only_matches_a_fence_around_everything(self) -> None:
        self.assertEqual(whole_fence_content(f'{FENCE}json\n{{"a": 1}}\n{FENCE}'), '{"a": 1}')
        self.assertIsNone(whole_fence_content(f'intro {FENCE}json\n{{}}\n{FENCE}'))
        self.assertEqual(whole_fence_content(f"{FENCE}text\nhello\n{FENCE}", ("json", "text")), "hello")
        self.assertEqual(whole_fence_content(f"{FENCE}text\nhello\n{FENCE}"), "text\nhello")  # not a json fence

    def test_fenced_candidates_lists_last_fence_first_then_whole_text(self) -> None:
        text = f'a {FENCE}json\n{{"n": 1}}\n{FENCE} b {FENCE}\n{{"n": 2}}\n{FENCE}'
        self.assertEqual(fenced_candidates(text)[:2], ['{"n": 2}', '{"n": 1}'])
        self.assertEqual(fenced_candidates(text)[-1], text.strip())

    def test_nested_objects_are_kept_or_skipped_on_request(self) -> None:
        text = 'x {"a": {"b": 1}} y {"c": 2}'
        self.assertEqual(list(iter_json_objects(text)), [{"a": {"b": 1}}, {"b": 1}, {"c": 2}])
        self.assertEqual(list(iter_json_objects(text, skip_nested=True)), [{"a": {"b": 1}}, {"c": 2}])

    def test_extract_json_recovers_the_last_object_of_a_loose_reply(self) -> None:
        self.assertEqual(extract_json('think {"a": 1} then {"a": 2, "n": {"x": 1}}'), {"a": 2, "n": {"x": 1}})
        self.assertEqual(extract_json(f'{FENCE}json\n{{"ok": true}}\n{FENCE}'), {"ok": True})
        with self.assertRaises(Exception):
            extract_json("no object here")

    def test_extract_complete_draft_json_never_scans_inside_a_broken_object(self) -> None:
        self.assertEqual(extract_complete_draft_json('{"scenes": []}'), {"scenes": []})
        with self.assertRaises(RuntimeError):
            extract_complete_draft_json('{"scenes": [{"lines": [{"text": "a"}]}')


if __name__ == "__main__":
    unittest.main()
