"""Prompt-cache stability of the script assistant's rewrite plan and dialogue attempts as translated for Anthropic.

The plan call and every attempt of a group must send the same system block and the same cached leading user
block (casts, summaries, nearby rows); each call's own instructions and fields follow after the cache breakpoint.
"""

from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import server.app  # noqa: F401  (registers the backend dependencies)
from llm_stream_fakes import anthropic_sse_events
from server.modules.script_assistant_jobs import run_script_assistant_job
from server.modules.script_assistant_plan_helpers import _fit_rewrite_plan_user, shared_group_context
from server.modules.script_assistant_prompt import SCRIPT_ASSISTANT_SHARED_SYSTEM, rewrite_plan_instructions, with_task
from server.modules.script_assistant_models import ScriptAssistantRequest
from server.modules.script_assistant_summary import clear_script_assistant_summary_cache
from server.registry import deps

REPLY = "A|新しい台詞です。||emoji=NONE|rate=1.00|gap=0.70|direction=穏やかに|cue=NONE"


class _Response:
    status = 200

    def __init__(self, stream: bool) -> None:
        self.stream = stream
        self.headers = {"content-type": "text/event-stream" if stream else "application/json"}
        self._body = json.dumps({
            "type": "message", "role": "assistant", "content": [{"type": "text", "text": REPLY}],
            "stop_reason": "end_turn", "usage": {"input_tokens": 5, "output_tokens": 3},
        }, ensure_ascii=False).encode()

    def __iter__(self):
        events = anthropic_sse_events(REPLY)
        return iter([("data: " + json.dumps(event, ensure_ascii=False) + "\n").encode() for event in events])

    def read(self, *_: Any) -> bytes:
        body, self._body = self._body, b""
        return b"" if self.stream else body

    def getheader(self, name: str, default: Any = None) -> Any:
        return self.headers.get(name.lower(), default)

    def close(self) -> None:
        pass


class _Connection:
    sent: list[dict[str, Any]] = []

    def __init__(self, *_: Any, **__: Any) -> None:
        self.sock = None
        self.last: dict[str, Any] = {}

    def request(self, method: str, path: str, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
        self.last = json.loads(body.decode("utf-8"))
        self.sent.append(self.last)

    def getresponse(self) -> _Response:
        return _Response(bool(self.last.get("stream")))

    def close(self) -> None:
        pass


def _project() -> dict[str, Any]:
    lines = [{"id": f"row-{index}", "characterId": "a" if index % 2 == 0 else "b", "text": f"これは{index}番目の台詞です。",
              "stageDirection": ""} for index in range(8)]
    return {
        "id": "cache-project", "title": "test",
        "characters": [{"id": "a", "name": "彩", "profile": "一人称: 私"}, {"id": "b", "name": "葵", "profile": "一人称: 僕"}],
        "settings": {"speechRate": 1.0, "lineGap": 0.7},
        "scenes": [{"id": "scene-1", "title": "一", "lines": lines}],
    }


def _run(operation: str, target: int, **where: Any) -> list[dict[str, Any]]:
    _Connection.sent = []
    request = ScriptAssistantRequest(
        operation=operation, **where, character_ids=["a", "b"], target_line_count=target,
        base_url="https://api.anthropic.com/v1", model="claude-sonnet-5-5", provider="openai", api_key="k",
    )
    job_id = f"cache-{operation}"
    deps.SCRIPT_ASSISTANT_JOBS[job_id] = {"id": job_id, "status": "planning", "cancelRequested": False}
    with patch("http.client.HTTPSConnection", _Connection), \
            patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/script-assistant-cache-test")), \
            patch("server.modules.script_assistant_fitting.context_limit", return_value=32768):
        run_script_assistant_job(job_id, request, _project())
    job = deps.SCRIPT_ASSISTANT_JOBS[job_id]
    assert job["status"] == "completed", job.get("message")
    # Summary calls (their own system, user = dialogue) are a separate feature.
    return [body for body in _Connection.sent
            if "system" in body and not str(body["messages"][0]["content"]).startswith('{"dialogue"')]


class ScriptAssistantCacheTests(unittest.TestCase):
    def assert_shared_prefix(self, sent: list[dict[str, Any]], *, instructions_cached: bool = False) -> None:
        self.assertEqual(len({json.dumps(body["system"], ensure_ascii=False) for body in sent}), 1)
        self.assertEqual(sent[0]["system"][0]["cache_control"], {"type": "ephemeral"})
        heads = [body["messages"][0]["content"][0] for body in sent]
        self.assertTrue(all(head == heads[0] for head in heads))
        self.assertEqual(heads[0]["cache_control"], {"type": "ephemeral"})
        for key in ("selected_casts", "recent_confirmed_context", "immutable_rows_inside_selection", "following_three_rows"):
            self.assertIn(f'"{key}"', heads[0]["text"])
        self.assertIn("一人称: 私", heads[0]["text"])
        tails = [body["messages"][0]["content"][1] for body in sent]
        self.assertTrue(all("cache_control" not in tail for tail in tails))
        if instructions_cached:  # the call's fixed instructions are part of the cached block; only per-call fields follow
            self.assertIn('"dialogue_instructions":', heads[0]["text"])
            self.assertTrue(all(tail["text"].startswith('"author_instruction":') for tail in tails))
        else:
            self.assertTrue(all(tail["text"].startswith('"task_instructions":') for tail in tails))

    def test_rewrite_plan_and_every_attempt_share_the_system_and_leading_context(self) -> None:
        sent = _run("rewrite", 3, line_ids=["row-5", "row-6"])
        self.assertGreaterEqual(len(sent), 4)  # plan + one attempt per accepted line
        self.assert_shared_prefix(sent)
        tails = [body["messages"][0]["content"][1]["text"] for body in sent]
        self.assertIn("書き直し構成担当", tails[0])
        self.assertTrue(all("書き直し構成担当" not in tail and '"rewrite_plan"' in tail for tail in tails[1:]))
        self.assertGreater(len({tail for tail in tails[1:]}), 1)

    def test_repeated_insert_attempts_share_the_system_and_leading_context(self) -> None:
        clear_script_assistant_summary_cache()
        sent = _run("insert", 3, scene_id="scene-1", before_line_id="row-5")
        self.assertGreaterEqual(len(sent), 2)
        self.assert_shared_prefix(sent, instructions_cached=True)
        # Rows before the recent window are summarized; that call has a text contract, so the job completes.
        self.assertTrue(any(str(body["messages"][0]["content"]).startswith('{"dialogue"') for body in _Connection.sent))

    def test_the_accepted_tail_carries_speaker_and_text_only(self) -> None:
        clear_script_assistant_summary_cache()
        sent = _run("insert", 3, scene_id="scene-1", before_line_id="row-5")
        tail = sent[1]["messages"][0]["content"][1]["text"]
        self.assertIn('"accepted_continuation_tail":[{"speaker":"彩","text":"新しい台詞です。"}]', tail)
        for internal in ("assistant_row", "characterId", "cueMarker", "freeTags", "originalLineId", "speechRate", "gapSeconds"):
            self.assertNotIn(internal, tail)

    def test_a_plan_that_does_not_fit_falls_back_to_the_compact_cast_index(self) -> None:
        cast = [{"alias": "A", "name": "彩", "script_context": "主役", "profile_details": {"profile": "長い設定" * 400}}]
        shared = shared_group_context(cast, {"distant_context": [], "middle_context": "", "recent": [],
                                             "anchors": [], "following": []}, "")
        value = with_task(dict(shared), rewrite_plan_instructions(), {"original_target_rows": []})
        with patch("server.modules.script_assistant_fitting.context_limit", return_value=2048):
            fitted = _fit_rewrite_plan_user(SCRIPT_ASSISTANT_SHARED_SYSTEM, value)
        self.assertEqual(fitted["selected_casts"], [{"alias": "A", "name": "彩", "role": "主役"}])
        self.assertEqual(shared["selected_casts"], cast)  # the attempts' shared block is untouched
        with patch("server.modules.script_assistant_fitting.context_limit", return_value=32768):
            roomy = _fit_rewrite_plan_user(SCRIPT_ASSISTANT_SHARED_SYSTEM, with_task(dict(shared), "x", {}))
        self.assertEqual(roomy["selected_casts"], cast)


if __name__ == "__main__":
    unittest.main()
