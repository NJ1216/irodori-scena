"""Planning, single-stage and dialogue calls of a v5 (tags) AI draft open with the same bytes (the casts and the theme),
so a local KV cache reuses that opening from one call to the next; v4.1 (emoji) jobs keep their pinned layout."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import server.app  # noqa: F401
from server.app import DraftRequest
from server.modules.draft_dialogue import generate_draft_dialogue
from server.modules.draft_planning import create_draft_plan
from server.registry import deps

ALIASES = {"cast-a": "A", "cast-b": "B"}
CHARACTERS = [
    {"id": "cast-a", "name": "彩", "profile": "明るい配信者", "profileDetails": {"personality": "明るい"}},
    {"id": "cast-b", "name": "葵", "profile": "落ち着いた相方", "profileDetails": {"role": "相方"}},
]


class _Captured(Exception):
    pass


def _request(control: str) -> DraftRequest:
    tags = control == "tags"
    return DraftRequest(
        provider="openai", base_url="http://127.0.0.1:9/v1", model="local", character_ids=list(ALIASES),
        target_minutes=3, theme="雨の日の配信で、二人が最近見つけた喫茶店を紹介する。", expression_control=control,
        tag_expressions=tags, emoji_expressions=not tags,
        cast_settings={cast_id: {"tag_expressions": tags, "emoji_expressions": not tags} for cast_id in ALIASES})


def _cast_context(request: DraftRequest) -> list[dict[str, Any]]:
    return deps.draft_cast_context(CHARACTERS, cast_alias_by_id=ALIASES, request=request)


def capture_calls(control: str) -> list[dict[str, Any]]:
    """The system and user of the planning call and of the first dialogue call, as the job sends them."""
    request = _request(control)
    cast_context = _cast_context(request)
    plan_cast = cast_context if deps.uses_shared_job_block(request) else deps.draft_text_cast_context(cast_context)
    captured: list[dict[str, Any]] = []

    def capture(_request: Any, **kwargs: Any) -> Any:
        captured.append({"system": kwargs["system"], "user": kwargs["user"]})
        raise _Captured

    with tempfile.TemporaryDirectory() as directory, \
            patch("server.modules.llm_completion_service.complete_records", side_effect=capture), \
            patch("server.modules.draft_dialogue._schema_stream_enabled", return_value=True):
        try:
            create_draft_plan(request, cast_context=plan_cast, chunk_count=1, target_characters=900,
                              token_budget=4096, debug_directory=Path(directory))
        except _Captured:
            pass
        try:
            generate_draft_dialogue(
                request, cast_context=deps.draft_dialogue_cast_context(cast_context),
                plan={"story_bible": "", "chapters": [{"title": "導入", "objective": "紹介する"}]},
                chapter={"title": "導入", "beats": ["D1.1|店を紹介する"]}, chapter_index=0,
                requested_characters=300, remaining_characters=900, accepted_dialogue={"lines": []},
                continuity_state="", token_budget=4096, cast_alias_by_id=ALIASES)
        except _Captured:
            pass
    return captured


def common_prefix(first: str, second: str) -> int:
    count = 0
    for left, right in zip(first, second):
        if left != right:
            break
        count += 1
    return count


class SharedStagePrefixTests(unittest.TestCase):
    def test_a_tags_job_opens_planning_and_dialogue_with_the_same_cast_and_theme_block(self) -> None:
        request = _request("tags")
        block = deps.draft_shared_job_block(request, _cast_context(request))
        plan, dialogue = capture_calls("tags")
        self.assertTrue(plan["system"].startswith(block))
        self.assertTrue(dialogue["system"].startswith(block))
        self.assertGreaterEqual(common_prefix(plan["system"], dialogue["system"]), len(block))
        self.assertIn("彩", block)
        self.assertIn(request.theme, block)
        self.assertIn('"tags":"許可"', block)  # the dialogue form keeps the cast tag switch

    def test_the_moved_entries_are_not_sent_twice_and_the_seeds_stay_with_planning(self) -> None:
        plan, dialogue = capture_calls("tags")
        self.assertNotIn("participating_casts", plan["user"])
        self.assertNotIn("theme_or_situation", plan["user"])
        self.assertEqual([item["cast"] for item in plan["user"]["reader_facing_introduction_seeds"]], ["A", "B"])
        request = _request("tags")
        self.assertNotIn("reader_facing_introduction_seed", deps.draft_shared_job_block(request, _cast_context(request)))
        keys = [next(iter(section)) for section in dialogue["user"]["sections"]]
        self.assertNotIn("participating_casts", keys)
        self.assertNotIn("theme_or_situation", keys)
        self.assertEqual(keys[0], "request_settings")

    def test_planning_receives_the_same_cast_fields_as_before_apart_from_the_tag_switch(self) -> None:
        request = _request("tags")
        cast_context = [{**cast, "reader_facing_role_seed": f"役{index}"}  # the cached-summary form carries a role seed
                        for index, cast in enumerate(_cast_context(request))]
        block = deps.draft_shared_job_block(request, cast_context)
        shared = json.loads(block.split("\n", 1)[1])["participating_casts"]
        seeds = {item["cast"]: item for item in deps.draft_introduction_seeds(cast_context)}
        rebuilt = [{**cast, **{key: value for key, value in seeds[cast["cast"]].items() if key != "cast"}} for cast in shared]
        before = deps.draft_text_cast_context(cast_context)  # what planning received when the casts were in its input
        for now, then in zip(rebuilt, before):
            self.assertEqual({**now, "preferences": None}, {**then, "preferences": None})
            # The only addition is the tag switch (tags / tag_kinds), which the planning prompt and schema never use.
            extra = {key: value for key, value in now["preferences"].items() if key not in then["preferences"]}
            self.assertIn("tags", extra)
            self.assertLessEqual(set(extra), {"tags", "tag_kinds"})
            self.assertEqual({key: now["preferences"][key] for key in then["preferences"]}, then["preferences"])
        self.assertEqual(seeds["A"]["reader_facing_role_seed"], "役0")

    def test_an_emoji_job_keeps_the_casts_and_theme_in_the_user_message(self) -> None:
        plan, dialogue = capture_calls("emoji")
        self.assertTrue(plan["system"].startswith("あなたは"))
        self.assertTrue(dialogue["system"].startswith("あなたは"))
        self.assertIn("participating_casts", plan["user"])
        keys = [next(iter(section)) for section in dialogue["user"]["sections"]]
        self.assertEqual(keys[:3], ["theme_or_situation", "request_settings", "participating_casts"])


if __name__ == "__main__":
    unittest.main()
