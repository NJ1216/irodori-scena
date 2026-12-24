"""AI direction on a local LLM (built-in or Ollama): one text row per line instead of a JSON object (measured 2026-12-24).

On Gemma 4 26B-A4B (oMLX) the JSON form ended after the first of 16-17 lines in 6 of 10 calls, either because the model
closed the array or because it wrote whitespace after "rate":. The job still reported every line as directed.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from direction_fixtures import direction_request, direction_row
from server.app import DraftDirectionRequest, DRAFT_JOBS, DRAFT_JOBS_LOCK, run_ai_direction
from server.modules.ai_direction_line_prompt import uses_line_protocol
from server.modules.ai_direction_prompt import build_direction_prompt
from server.modules.ai_direction_tags import tag_row_flags, without_leaked_tag_records

CASTS = {"cast-a": {"tag_expressions": True}}
LINE_IDS = ["line-1", "line-2", "line-3"]


def _request(**overrides: Any) -> Any:
    return direction_request(**{"provider": "scena-local", "line_ids": LINE_IDS, "cast_settings": CASTS,
                                "sound_tags": True, "scope_tags": True, **overrides})


def _system(**overrides: Any) -> str:
    request = _request(**overrides)
    return build_direction_prompt(request, [{**direction_row(), **tag_row_flags(request, "cast-a")}], [], [], [])[0]


def _run(response: str, **overrides: Any) -> tuple[list[dict[str, Any]], dict[str, Any], Any]:
    project = {"characters": [{"id": "cast-a", "name": "彩"}], "scenes": [{"lines": [
        {"id": line_id, "characterId": "cast-a", "text": "おはよう。今日もよろしくね。", "takes": []} for line_id in LINE_IDS]}]}
    job_id = "ai_direction_line_protocol_test"
    with DRAFT_JOBS_LOCK:
        DRAFT_JOBS[job_id] = {"id": job_id, "status": "planning", "cancelRequested": False}
    try:
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("server.modules.project_repository.read_project", return_value=project),
            patch("server.modules.project_repository.write_project"),
            patch("server.modules.workspace.draft_debug_directory", return_value=Path(directory)),
            patch("server.modules.draft_capability.build_direction_capability_profile", return_value={}),
            patch("server.modules.llm_completion_service._schema_enabled", return_value=True),
            patch("server.modules.llm_client.openai_stream_text_completion", return_value=response) as completion,
        ):
            run_ai_direction(job_id, _request(**overrides))
        with DRAFT_JOBS_LOCK:
            return project["scenes"][0]["lines"], dict(DRAFT_JOBS[job_id]), completion
    finally:
        with DRAFT_JOBS_LOCK:
            DRAFT_JOBS.pop(job_id, None)


class LineProtocolPromptTests(unittest.TestCase):
    def test_only_a_tags_direction_job_on_a_local_llm_uses_it(self) -> None:
        for provider in ("scena-local", "ollama"):
            self.assertTrue(uses_line_protocol(_request(provider=provider)))
        draft_pass = DraftDirectionRequest(**_request(provider="ollama").model_dump())
        self.assertFalse(uses_line_protocol(draft_pass))
        for other in ({"provider": "openai"}, {"provider": "lmstudio"}, {"expression_control": "emoji"}):
            with self.subTest(other=other):
                self.assertFalse(uses_line_protocol(_request(**other)))

    def test_the_whole_line_delivery_has_its_own_field_without_a_position(self) -> None:
        system = _system()
        self.assertIn("L番号|base=値|rate=値|gap=値|tags=値|direction=値", system)
        self.assertNotIn("line_start", system)
        self.assertNotIn("JSON", system)
        self.assertNotIn("line_start", _system(overwrite_existing=True))

    def test_the_row_offers_only_the_fields_the_job_asks_for(self) -> None:
        system = _system(tag_expressions=False, sound_tags=False, scope_tags=False, gap_seconds=False)
        self.assertIn("L番号|rate=値|direction=値", system)
        for absent in ("base=", "gap=", "tags=", "whisper"):
            self.assertNotIn(absent, system)

    def test_every_combination_of_items_builds_a_prompt(self) -> None:
        for expression, sound, scope in ((True, False, False), (False, True, False), (False, False, True)):
            system = _system(tag_expressions=expression, sound_tags=sound, scope_tags=scope, speech_rate=False)
            self.assertEqual("base=値" in system, expression)
            self.assertIn("tags=値", system)


class LineProtocolJobTests(unittest.TestCase):
    def test_the_call_sends_no_schema_and_directs_every_line(self) -> None:
        rows = "\n".join(f"L{n}|base={base}|rate=1.00|gap=0.5|direction=自然に" for n, base in enumerate(("worried", "gentle", "delighted"), 1))
        lines, job, completion = _run(rows)
        self.assertIsNone(completion.call_args.kwargs.get("response_format"))
        self.assertEqual([line["baseDelivery"] for line in lines], [["worried"], ["gentle"], ["delighted"]])
        self.assertEqual([line["gapSeconds"] for line in lines], [0.5] * 3)
        self.assertEqual((job["status"], job["performanceCompletedLines"], job["performanceTotalLines"]), ("completed", 3, 3))

    def test_an_ollama_call_sends_no_schema_and_leaves_no_tag_record_in_the_stage_direction(self) -> None:
        rows = "L1|base=calm|rate=0.90|gap=2.00|direction=<slow>@おはよう。と、静かに名前を提示して\nL2|base=gentle|direction=自然に"
        with patch("server.modules.ollama_native.ollama_native_completion", return_value=(rows, None)) as native:
            lines, job, _ = _run(rows, provider="ollama")
        for call in native.call_args_list:
            self.assertIsNone(call.kwargs.get("format_schema"))
        self.assertEqual([line.get("baseDelivery") for line in lines], [["calm"], ["gentle"], None])
        self.assertEqual(lines[0]["stageDirection"], "と、静かに名前を提示して")
        self.assertEqual(job["missingLineIds"], ["line-3"])

    def test_a_leaked_record_leaves_the_rest_of_the_stage_direction_verbatim(self) -> None:
        for written, kept in (
            ("<slow>@メモスコア</slow>。最後に、その名前を噛みしめるように", "最後に、その名前を噛みしめるように"),
            ("静かに calm@line_start", "静かに"),
            ("静かに。soft breathy sigh@メモスコア", "静かに。"),
            ("@知らない語、そのまま", "@知らない語、そのまま"),
            ("メモスコアという名前を、ゆっくりと", "メモスコアという名前を、ゆっくりと"),
        ):
            with self.subTest(written=written):
                self.assertEqual(without_leaked_tag_records(written, "[calm]メモスコア。"), kept)

    def test_another_provider_keeps_the_schema(self) -> None:
        _, _, completion = _run('{"records": [{"line": "L1", "tags": "calm@line_start"}]}', provider="openai")
        self.assertIsNotNone(completion.call_args.kwargs.get("response_format"))

    def test_rows_that_never_came_are_not_counted_as_directed(self) -> None:
        for response, overrides in (
            ("L1|base=gentle|rate=1.00", {}),
            (json.dumps({"records": [{"line": "L1", "tags": "gentle@line_start"}]}), {"provider": "openai"}),
        ):
            with self.subTest(response=response):
                lines, job, _ = _run(response, **overrides)
                self.assertEqual(lines[0]["baseDelivery"], ["gentle"])
                self.assertNotIn("baseDelivery", lines[1])
                self.assertEqual((job["status"], job["performanceCompletedLines"], job["performanceTotalLines"]), ("completed", 1, 3))
                self.assertEqual(job["missingLineIds"], ["line-2", "line-3"])

    def test_a_malformed_row_does_not_hide_its_siblings(self) -> None:
        lines, job, _ = _run("L1|base=gentle\nL2 おはよう\nL3|base=よくわからない|tags=surprised@存在しない|rate=1.00")
        self.assertEqual(lines[0]["baseDelivery"], ["gentle"])
        self.assertEqual(lines[2]["speechRate"], 1.0)
        self.assertNotIn("baseDelivery", lines[2])
        self.assertEqual(job["performanceCompletedLines"], 2)

    def test_an_answer_without_any_requested_row_fails_instead_of_reporting_success(self) -> None:
        lines, job, completion = _run("承知しました。演出を考えます。")
        self.assertEqual((job["status"], job["performanceCompletedLines"], completion.call_count), ("failed", 0, 1))
        self.assertNotIn("baseDelivery", lines[0])


if __name__ == "__main__":
    unittest.main()
