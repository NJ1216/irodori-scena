from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from pathlib import Path
from unittest.mock import patch


from server.modules.draft_plan_contracts import plan_from_records
from server.modules.draft_planning import _plan_script_title as plan_script_title
from server.app import (
    DraftRequest,
    create_draft_plan,
    draft_theme_sections,
)


class DraftPlanFallbackTests(unittest.TestCase):
    def test_empty_plan_fallback_preserves_all_theme_sections_without_prefix_duplication(self) -> None:
        request = DraftRequest(
            base_url="http://127.0.0.1:9999/v1", model="test-model",
            character_ids=["cast-a"], target_minutes=5,
            theme="店へ到着する。\n\nパンケーキを食べる。\n\n次回の約束をして解散する。",
        )
        with patch("server.modules.llm_client.openai_text_completion", return_value=""):
            plan = create_draft_plan(
                request, cast_context=[{"cast": "A", "name": "彩"}], chunk_count=1,
                target_characters=1_800, token_budget=2_048, debug_directory=Path("/tmp"),
            )
        self.assertTrue(plan["_planning_fallback_used"])
        self.assertEqual(plan["_planning_fallback_reason"], "empty_response")
        self.assertEqual(len(plan["_source_sections"]), 3)
        fallback_texts = [beat for chapter in plan["chapters"] for beat in chapter["beats"]]
        self.assertEqual(fallback_texts[:3], [
            section["text"] for section in draft_theme_sections(request.theme)
        ])
        self.assertIsNone(plan["_author_ending"])
        self.assertIn("次回の約束をして解散する。", fallback_texts)

    def _plan_for(self, response: str) -> dict:
        request = DraftRequest(
            base_url="http://127.0.0.1:9999/v1", model="test-model",
            character_ids=["cast-a"], target_minutes=5, theme="駅のホームで再会する。",
        )
        with patch("server.modules.llm_client.openai_text_completion", return_value=response):
            return create_draft_plan(
                request, cast_context=[{"cast": "A", "name": "彩"}], chunk_count=1,
                target_characters=1_800, token_budget=2_048, debug_directory=Path("/tmp"),
            )

    def test_missing_plan_title_uses_the_first_model_chapter_title(self) -> None:
        # Recorded local-model plan: story and one chapter, but no title record.
        plan = self._plan_for("\n".join((
            "STORY|駅のホームでの再会",
            "CHAPTER|1|ホームの　再会",
            "OBJECTIVE|再会した二人が共にあることを確認する。",
            "BEAT|人混みで互いを認識する",
            "END_CHAPTER",
        )))
        self.assertFalse(plan["_planning_fallback_used"])
        self.assertEqual(plan["title"], "ホームの 再会")

    def test_recorded_json_plan_without_title_record_has_a_chapter_title_to_use(self) -> None:
        recorded = {"records": [
            {"kind": "story", "text": "駅のホームでの再会と、共にあることの確認"},
            {"kind": "chapter", "index": 1, "title": "ホームの再会", "objective": "再会を確認する。",
             "scenes": [{"purpose": "再会の予兆と認識", "start": "人混み", "end": "声をかける"}]},
        ]}
        plan = plan_from_records(tuple(recorded["records"]))
        self.assertEqual(plan["title"], "")
        self.assertEqual(plan_script_title(plan), "ホームの再会")

    def test_plan_title_wins_and_fallback_chapter_titles_are_not_used(self) -> None:
        self.assertEqual(plan_script_title({"title": "駅の約束", "chapters": [{"title": "ホームの再会"}]}), "駅の約束")
        self.assertEqual(plan_script_title({"title": "", "chapters": [{"title": ""}, {"title": "二章"}]}), "二章")
        self.assertEqual(plan_script_title({"title": " ", "chapters": [{"title": ""}]}), "生成台本")

    def test_titles_drop_invisible_characters_and_protocol_markers_per_candidate(self) -> None:
        zwsp = chr(0x200B)
        self.assertEqual(
            plan_script_title({"title": "", "chapters": [{"title": "a" + zwsp + "b::SOURCE|x|c"}]}), "ab c",
        )
        self.assertEqual(plan_script_title({"title": "t" + zwsp, "chapters": [{"title": "章"}]}), "t")
        self.assertEqual(
            plan_script_title({"title": zwsp, "chapters": [{"title": zwsp}, {"title": "二章"}]}), "二章",
        )

    def test_missing_plan_and_chapter_titles_keep_the_default_title(self) -> None:
        plan = self._plan_for("\n".join((
            "CHAPTER|1|", "OBJECTIVE|再会する。", "BEAT|駅で会う", "END_CHAPTER",
        )))
        self.assertEqual(plan["title"], "生成台本")

    def test_partial_plan_is_accepted_without_exposing_technical_block_count(self) -> None:
        request = DraftRequest(
            base_url="http://127.0.0.1:9999/v1",
            model="test-model",
            character_ids=["cast-a", "cast-b"],
            target_minutes=1,
            theme="教室で答えを相談する。",
        )
        response = "\n".join((
            "TITLE|放課後の相談",
            "CAST_CONTEXT|A|相談役|落ち着いて相手の話を聞く人物。",
            "CHAPTER|1|相談の始まり",
            "OBJECTIVE|問題を確認する",
            "BEAT|二人が問題を読み直す",
            "END_CHAPTER",
        ))
        with patch("server.modules.llm_client.openai_text_completion", return_value=response) as completion:
            plan = create_draft_plan(
                request,
                cast_context=[{"cast": "A", "name": "彩"}, {"cast": "B", "name": "莉里"}],
                chunk_count=25,
                target_characters=12_960,
                token_budget=2_048,
                debug_directory=Path("/tmp"),
            )
        completion.assert_called_once()
        self.assertEqual(completion.call_args.kwargs["max_tokens"], 2_048)
        self.assertEqual(len(plan["chapters"]), 1)
        planning_user = completion.call_args.kwargs["user"]
        self.assertNotIn("chunk_count", planning_user)
        self.assertNotIn("required_chapters", planning_user)
        self.assertNotIn("target_spoken_characters", planning_user)
