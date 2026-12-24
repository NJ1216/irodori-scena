"""The line count and end of each scene stated to an Ollama model (docs/notes/ai-draft-pipeline.md, scene length)."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from typing import Any
from unittest.mock import patch

from server.modules.draft_dialogue import generate_draft_dialogue
from server.modules.draft_scene_length import add_scene_length_rule
from server.modules.llm_contracts import LlmContractResult, LlmTransportResult
from server.app import DraftRequest


def _targets(shares: dict[str, int], lines: list[dict[str, Any]]) -> dict[str, Any]:
    user = {"sections": [{"current_request": {"source_target_characters": shares, "recommended_new_line_count": 2,
                                              "source_recommended_line_count": {}}}]}
    add_scene_length_rule(user, lines)
    return user["sections"][0]["current_request"]


class SceneLengthRuleTests(unittest.TestCase):
    def test_line_counts_follow_the_real_line_length_and_a_begun_scene_is_continued(self) -> None:
        short = [{"text": "あ" * 20, "development_id": "D1.1"}] * 8
        cases = (  # shares, accepted lines, expected counts
            ({"D1.1": 80}, [], {"D1.1": 3}),  # not the 2 lines of the prompt's 45 characters per line
            ({"D1.2": 80}, short[:7], {"D1.2": 3}),  # too few lines to measure
            ({"D1.1": 100, "D1.2": 200}, short, {"D1.1": 5, "D1.2": 10}),
            ({"D1.2": 90}, [{"text": "……。", "development_id": "D1.1"}] * 8, {"D1.2": 5}),
            ({"D1.2": 20}, short, {"D1.2": 2}),
        )
        for shares, lines, expected in cases:
            with self.subTest(shares=shares, lines=len(lines)):
                targets = _targets(shares, lines)
                self.assertEqual(targets["source_recommended_line_count"], expected)
                self.assertEqual(targets["recommended_new_line_count"], sum(expected.values()))
                self.assertEqual(targets["source_target_characters"], shares)
        rule = _targets({"D1.1": 100, "D1.2": 200}, short)["scene_length_rule"]
        self.assertIn("D1.1は続きを5行、合計約100文字で書く。D1.2は10行、合計約200文字で書く。", rule)

    def _request(self, **changes: Any) -> dict[str, Any]:
        request = DraftRequest(**{"provider": "ollama", "base_url": "http://127.0.0.1:9999/v1", "model": "m",
                                  "character_ids": ["cast-a"], "target_minutes": 1, "theme": "再会する。",
                                  "expression_control": "tags", **changes})
        response = LlmContractResult(records=(), mode="schema", raw_response="", manifest=(),
                                     transport=LlmTransportResult(content="", partial=True))
        with patch("server.modules.llm_completion_service.complete_records", return_value=response) as sent, \
                patch("server.modules.llm_registry_metadata.resolve_llm_capabilities", return_value={}):
            generate_draft_dialogue(
                request, cast_context=[{"cast": "A", "name": "莉里"}], plan={"story_bible": "", "chapters": []},
                chapter={"title": "章", "beats": ["D1.1|導入"]}, chapter_index=0, requested_characters=80,
                remaining_characters=320, accepted_dialogue={"lines": []}, continuity_state="",
                completion_ledger={"completed_sources": [], "completed_chapters": [], "confirmed_closing_states": []},
                token_budget=6144, cast_alias_by_id={"cast-a": "A"}, source_targets={"D1.1": 80})
        return next(value for section in sent.call_args.kwargs["user"]["sections"] for value in section.values()
                    if isinstance(value, dict) and "source_target_characters" in value)

    def test_only_an_ollama_tags_job_is_told_the_rule(self) -> None:
        self.assertIn("D1.1は3行", self._request()["scene_length_rule"])
        for changes in ({"provider": "scena-local"}, {"provider": "openai"}, {"expression_control": "emoji"}):
            with self.subTest(changes=changes):
                self.assertNotIn("scene_length_rule", self._request(**changes))

    def test_a_piece_the_context_made_smaller_is_not_told_to_finish_its_scene(self) -> None:
        with patch("server.modules.draft_dialogue.fit_dialogue_request", return_value=(["D1.1"], 79, 600)):
            self.assertNotIn("scene_length_rule", self._request())


if __name__ == "__main__":
    unittest.main()
