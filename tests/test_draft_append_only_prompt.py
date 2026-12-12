"""AI draft v5 dialogue calls: append-only prompt order and Anthropic's history breakpoint.

Recorded jobs (2026-12-11) showed the reuse between consecutive dialogue calls, for local KV caches and Anthropic's
prompt cache alike, stuck just before current_packet, because the per-call fields came before the growing accepted
history. v5 sends the stable entries, then the history, then the per-call fields; v4.1 keeps its pinned order.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from test_llm_prompt_cache import (
    DEVELOPMENTS, DRAFT_ALIASES, DRAFT_CAST, DRAFT_CHAPTERS, SOURCE_CHAPTERS, _Connection, _draft_request, _Response,
)
from server.modules.anthropic_messages import messages_payload
from server.modules.draft_call_fit import dialogue_request_targets
from server.modules.draft_dialogue import generate_draft_dialogue
from server.modules.draft_forward_job import _packet_context
from server.modules.llm_prompt_profile import HISTORY_LINES_PER_BLOCK, canonical_prompt_json

V5_ORDER = ["request_settings", "story_bible_and_global_outline", "accepted_dialogue_so_far", "previous_chapter_state",
            "current_packet", "completion_ledger", "current_request"]


def _lines(count: int) -> list[dict[str, Any]]:
    return [{"character_id": ("A", "B", "C")[index % 3], "text": f"受理済みの台詞{index}です。"} for index in range(count)]


def _send(control: str, sources: tuple[str, ...], accepted: int) -> dict[str, Any]:
    """The Messages request of one dialogue call with 'accepted' lines already accepted."""
    _Connection.sent = []
    selected = [item for items in DEVELOPMENTS for item in items if item.split("|", 1)[0] in sources]
    body = json.dumps({"developments": [{"id": source, "lines": [{"speaker": "A", "text": "続きです。"}],
                                         "complete": True} for source in sources]}, ensure_ascii=False)
    with tempfile.TemporaryDirectory() as directory, patch("http.client.HTTPSConnection", _Connection), \
            patch.object(_Response, "body", body), \
            patch("server.modules.llm_completion_service._schema_enabled", return_value=True), \
            patch("server.modules.draft_dialogue._schema_stream_enabled", return_value=True):
        generate_draft_dialogue(
            _draft_request(control), cast_context=DRAFT_CAST,
            plan={"story_bible": "雨の喫茶店", "chapters": DRAFT_CHAPTERS},
            chapter=_packet_context(DRAFT_CHAPTERS, selected, SOURCE_CHAPTERS),
            chapter_index=SOURCE_CHAPTERS[sources[0]], requested_characters=300, remaining_characters=900,
            accepted_dialogue={"lines": _lines(accepted)}, continuity_state="前の章の終わり" if accepted else "",
            token_budget=4096, cast_alias_by_id=DRAFT_ALIASES, source_targets={source: 150 for source in sources},
            debug_response_path=Path(directory) / "dialogue.txt")
    return next(item for item in _Connection.sent if "output_config" in item)


def _user_text(body: dict[str, Any]) -> str:
    content = body["messages"][0]["content"]
    return content if isinstance(content, str) else "".join(block["text"] for block in content)


def _common(one: str, two: str) -> int:
    return next((index for index, (a, b) in enumerate(zip(one, two)) if a != b), min(len(one), len(two)))


class AppendOnlyOrderTests(unittest.TestCase):
    def test_v5_sends_the_history_before_the_per_call_fields(self) -> None:
        user = json.loads(_user_text(_send("tags", ("D2.1",), 20)))
        self.assertEqual([next(iter(section)) for section in user["sections"]], V5_ORDER)
        history = user["sections"][2]["accepted_dialogue_so_far"]
        self.assertEqual(list(history), ["recent_complete_lines", "accepted_spoken_characters",
                                         "resent_recent_line_count"])
        self.assertEqual(history["resent_recent_line_count"], 20)
        self.assertIn("target_new_spoken_characters", dialogue_request_targets(user))
        self.assertNotIn("accepted_dialogue_so_far", dialogue_request_targets(user))

    def test_an_earlier_call_is_a_byte_prefix_of_the_next_up_to_its_history_end(self) -> None:
        first, second = _send("tags", ("D2.1",), 20), _send("tags", ("D3.1", "D3.2"), 37)
        self.assertEqual(first["system"], second["system"])
        one, two = _user_text(first), _user_text(second)
        history_end = one.index('","accepted_spoken_characters"')
        self.assertEqual(one[:history_end], two[:history_end])
        self.assertLess(history_end, one.index('"current_packet"'))

    def test_v41_keeps_its_order_where_reuse_stops_before_the_history(self) -> None:
        """The recorded root cause, kept for v4.1 (pinned): the next call differs before its history starts."""
        one, two = _user_text(_send("emoji", ("D2.1",), 20)), _user_text(_send("emoji", ("D3.1", "D3.2"), 37))
        sections = [next(iter(section)) for section in json.loads(two)["sections"]]
        self.assertEqual(sections[-1], "accepted_dialogue_and_current_request")
        self.assertLess(_common(one, two), two.index("accepted_dialogue_so_far"))


class HistoryBreakpointTests(unittest.TestCase):
    def test_the_blocks_join_to_the_sent_text_and_stay_within_four_breakpoints(self) -> None:
        for accepted in (0, 15, 16, 20, 37, 64):
            with self.subTest(accepted=accepted):
                body = _send("tags", ("D2.1",), accepted)
                text = _user_text(body)
                self.assertEqual(text, canonical_prompt_json(json.loads(text)))
                content = body["messages"][0]["content"]
                marks = [block for block in [*body["system"], *content] if "cache_control" in block]
                self.assertEqual(len(marks), 3 if accepted >= HISTORY_LINES_PER_BLOCK else 2)
                self.assertTrue(all(block["text"] for block in content))
                self.assertNotIn("cache_control", content[-1])
                self.assertEqual(len(content), 2 + accepted // HISTORY_LINES_PER_BLOCK)

    def test_the_previous_calls_marked_end_is_a_block_boundary_of_the_next_call(self) -> None:
        first, second = _send("tags", ("D2.1",), 20), _send("tags", ("D3.1", "D3.2"), 37)
        one, two = first["messages"][0]["content"], second["messages"][0]["content"]
        written = "".join(block["text"] for block in one[:-1])  # up to the previous call's history mark
        self.assertIn("cache_control", one[-2])
        boundaries = {"".join(block["text"] for block in two[:index]) for index in range(1, len(two))}
        self.assertIn(written, boundaries)
        self.assertIn("cache_control", two[-2])
        self.assertTrue(written.endswith(f"受理済みの台詞{HISTORY_LINES_PER_BLOCK - 1}です。"))

    def test_v41_and_uncached_calls_get_no_history_breakpoint(self) -> None:
        emoji = _send("emoji", ("D2.1",), 37)
        self.assertEqual(len(emoji["messages"][0]["content"]), 2)
        tags = _send("tags", ("D2.1",), 37)
        payload = {"model": "claude-sonnet-5-5", "messages": [
            {"role": "system", "content": "S"}, {"role": "user", "content": _user_text(tags)}]}
        self.assertIsInstance(messages_payload(payload, cache=False)["messages"][0]["content"], str)


if __name__ == "__main__":
    unittest.main()
