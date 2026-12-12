"""Short drafts write the outline and the dialogue in one call (docs/notes/ai-draft-pipeline.md): routing, the title /
cast / outline header accepted part by part, the dialogue accepted record by record, and the continuation call."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import server.app  # noqa: F401
from server.app import DraftRequest
from server.modules.draft_dialogue import _dialogue_contract, generate_draft_dialogue
from server.modules.draft_dialogue_prompt import dialogue_expression, dialogue_system_prompt
from server.modules.draft_call_fit import fit_dialogue_request, output_reservation
from server.modules.draft_single_stage import (
    SINGLE_STAGE_SOURCE, apply_single_stage_header, single_stage_eligible, single_stage_header, single_stage_header_tokens,
    single_stage_plan,
)
from server.modules.llm_contracts import extract_contract_records
from server.registry import deps

ALIASES = {"cast-a": "A", "cast-b": "B"}
CHARACTERS = [{"id": "cast-a", "name": "彩", "profileDetails": {}}, {"id": "cast-b", "name": "葵", "profileDetails": {}}]
HEADER = {"title": "雨の喫茶店", "casts": [{"cast": "A", "role": "案内役", "description": "彩は喫茶店を見つけた配信者。"},
                                       {"cast": "B", "role": "聞き役", "description": "葵は彩の相方。"}],
          "outline": ["挨拶する。", "店の特徴を話す。", "次の約束で締める。"]}


def _request(minutes: float = 1, control: str = "emoji") -> DraftRequest:
    return DraftRequest(base_url="http://127.0.0.1:9/v1", provider="openai", model="test-model",
                        character_ids=list(ALIASES), target_minutes=minutes, theme="雨の日に見つけた喫茶店を紹介する。",
                        expression_control=control)


def _json_response(lines: list[dict[str, Any]], complete: bool = True, **header: Any) -> str:
    body = {**HEADER, **header, "developments": [{"id": SINGLE_STAGE_SOURCE, "lines": lines, "complete": complete}]}
    return json.dumps(body, ensure_ascii=False)


ROWS = [{"speaker": "A", "text": "こんにちは、今日は雨ですね。", "emoji": None, "rate": "1.00", "gap": "0.70",
         "direction": "明るく", "cue": None},
        {"speaker": "B", "text": "駅前の喫茶店に入ってみたんだ。", "emoji": None, "rate": "1.00", "gap": "0.70",
         "direction": "穏やかに", "cue": None}]


def _remote(minutes: float = 1, control: str = "tags", **fields: Any) -> DraftRequest:
    values = {"base_url": "https://api.anthropic.com/v1", "provider": "openai", "model": "claude-sonnet-5-5",
              "character_ids": list(ALIASES), "target_minutes": minutes, "theme": "雨の日に見つけた喫茶店を紹介する。",
              "expression_control": control, **fields}
    return DraftRequest(**values)


class RoutingTests(unittest.TestCase):
    def test_a_short_v5_draft_on_a_remote_structured_endpoint_is_single_stage(self) -> None:
        self.assertTrue(single_stage_eligible(_remote(1), 330, 600, structured=True, provider_output_limit=LIMIT))
        self.assertTrue(single_stage_eligible(_remote(2), 600, 600, structured=True, provider_output_limit=LIMIT))

    def test_longer_or_oversized_drafts_keep_the_hierarchical_pipeline(self) -> None:
        self.assertFalse(single_stage_eligible(_remote(5.5), 500, 900, structured=True, provider_output_limit=LIMIT))
        self.assertFalse(single_stage_eligible(_remote(6), 900, 2000, structured=True, provider_output_limit=LIMIT))
        self.assertFalse(single_stage_eligible(_remote(2), 640, 600, structured=True, provider_output_limit=LIMIT))

    def test_unmeasured_routes_keep_the_hierarchical_pipeline(self) -> None:
        def eligible(request: DraftRequest, *, structured: bool = True, limit: Any = LIMIT) -> bool:
            return single_stage_eligible(request, 330, 600, structured=structured, provider_output_limit=limit)

        self.assertFalse(eligible(_remote(control="emoji")))  # v4.1
        self.assertFalse(eligible(_remote(), structured=False))  # one-line protocol
        self.assertFalse(eligible(_remote(), limit=None))  # unknown output limit: no room known for the header
        for base_url in ("http://192.168.1.5:11434", "http://studio:1234/v1", "http://127.0.0.1:8080/v1",
                         "http://localhost:8000/v1", "http://10.0.0.8:8000/v1", "http://studio.local:1234/v1",
                         "http://100.101.102.103:8000/v1", "https://gpu.tail" + "0a1b2c" + ".ts.net/v1", "http://box.lan/v1",
                         "http://llm.home.arpa/v1", "https://llm.example.com/v1",  # unknown OpenAI-compatible remote
                         "https://api.openai.com/v1", "https://generativelanguage.googleapis.com/v1beta/openai",
                         "http://api.anthropic.com/v1", "https://api.anthropic.com.example.com/v1"):  # not yet measured
            for provider in ("openai", "ollama", "lmstudio"):
                self.assertFalse(eligible(_remote(provider=provider, base_url=base_url)), (provider, base_url))

    def test_the_header_is_reserved_on_top_of_the_dialogue_output(self) -> None:
        request = _remote()
        with patch("server.modules.llm_completion_service.complete_records", side_effect=RuntimeError("stop")), \
                patch("server.modules.draft_dialogue.fit_dialogue_request", wraps=fit_dialogue_request) as fit:
            for single_stage in (True, False):
                with self.assertRaises(RuntimeError):
                    _generate(request, single_stage=single_stage)
        reserved = [call.kwargs["extra_output_tokens"] for call in fit.call_args_list]
        self.assertEqual(reserved, [single_stage_header_tokens(2), 0])
        self.assertGreater(single_stage_header_tokens(3), single_stage_header_tokens(2))

    def test_the_header_raises_the_output_budget_only_within_a_known_provider_limit(self) -> None:
        def fitted(profile: dict[str, Any], budget: int, extra: int) -> tuple[int, int]:
            user = {"sections": [{"current_packet": [{"beats": ["D1.1|x"]}]},
                                 {"accepted_dialogue_and_current_request": {"recommended_new_line_count": 7}}]}
            with patch("server.modules.draft_capability.active_draft_capability_profile", return_value=profile):
                _sources, requested, tokens = fit_dialogue_request(_remote(), "s", user, 300, budget, extra_output_tokens=extra)
            return requested, tokens

        dialogue = output_reservation(300, max(20, 300 / 7))
        self.assertEqual(fitted({"providerOutputTokenLimit": LIMIT}, 8192, 500), (300, dialogue + 500))
        requested, tokens = fitted({"providerOutputTokenLimit": dialogue + 200}, dialogue, 500)  # capped by the limit
        self.assertLessEqual(tokens, dialogue + 200)
        self.assertLess(requested, 300)
        for profile in ({}, {"providerOutputTokenLimit": None}):  # unknown limit: never more than the dialogue budget
            requested, tokens = fitted(profile, dialogue, 500)
            self.assertLessEqual(tokens, dialogue)
            self.assertLess(requested, 300)  # the header is taken out of the dialogue share instead

    def test_the_plan_has_one_final_development_and_planning_defaults(self) -> None:
        plan = single_stage_plan(_request())
        self.assertTrue(plan["_single_stage"])
        self.assertEqual(len(plan["chapters"]), 1)
        self.assertEqual((plan["title"], plan["cast_contexts"]), ("", {}))
        self.assertIn("expand", str(plan["_theme_adaptation"]["mode"]))


class HeaderAcceptanceTests(unittest.TestCase):
    def test_a_complete_header_fills_the_plan(self) -> None:
        header = single_stage_header(_json_response(ROWS), {"A", "B"})
        plan = single_stage_plan(_request())
        apply_single_stage_header(plan, header)
        self.assertEqual(plan["title"], "雨の喫茶店")
        self.assertEqual(plan["chapters"][0]["title"], "雨の喫茶店")
        self.assertEqual(plan["cast_contexts"]["B"], {"role": "聞き役", "description": "葵は彩の相方。"})
        self.assertEqual(plan["story_bible"], "挨拶する。\n店の特徴を話す。\n次の約束で締める。")

    def test_a_truncated_header_keeps_its_closed_parts_and_invents_nothing(self) -> None:
        text = _json_response(ROWS)
        cut = text[:text.index("葵は彩")]  # inside the second cast introduction
        header = single_stage_header(cut, {"A", "B"})
        self.assertEqual(header["title"], "雨の喫茶店")
        self.assertEqual(list(header["casts"]), ["A"])
        self.assertEqual(header["outline"], [])
        plan = single_stage_plan(_request())
        apply_single_stage_header(plan, header)
        self.assertEqual(plan["story_bible"], "")  # no outline arrived: the default stays

    def test_bad_records_are_dropped_one_by_one(self) -> None:
        casts = [{"cast": "Z", "role": "謎", "description": "未知のキャスト。"}, {"cast": "A", "role": "", "description": ""},
                 {"cast": "B", "role": "聞き役", "description": "葵です。"}, {"cast": "B", "role": "別", "description": "重複。"}]
        header = single_stage_header(_json_response(ROWS, title="雨の喫茶店😊", casts=casts, outline=["流れ", 3]), {"A", "B"})
        self.assertEqual(header["title"], "雨の喫茶店")
        self.assertEqual(header["casts"], {"B": {"role": "聞き役", "description": "葵です。"}})
        self.assertEqual(header["outline"], ["流れ"])

    def test_header_text_is_one_line_without_control_characters_or_protocol_markers(self) -> None:
        zero_width, bell, line_separator = chr(0x200B), chr(7), chr(0x2028)
        casts = [{"cast": "A", "role": "案内\n役", "description": "彩は配信者。\n::SOURCE|D1.1\nNORMAL|A|台詞"},
                 {"cast": "B", "role": f"聞き役{zero_width}", "description": f"{bell}葵は\r\n相方。::SOURCE_END|D1.1"}]
        text = _json_response(ROWS, title=f"一行目\n::SOURCE|D1.1\t二行目{line_separator}", casts=casts,
                              outline=["挨拶\nする。", "::OUTLINE|締める。"])
        header = single_stage_header(text, {"A", "B"})
        self.assertEqual(header["title"], "一行目 二行目")
        self.assertEqual(header["casts"]["A"], {"role": "案内 役", "description": "彩は配信者。 NORMAL|A|台詞"})
        self.assertEqual(header["casts"]["B"], {"role": "聞き役", "description": "葵は 相方。"})
        self.assertEqual(header["outline"], ["挨拶 する。", "締める。"])
        for value in [header["title"], *header["outline"], *(v for cast in header["casts"].values() for v in cast.values())]:
            self.assertNotIn("::", value)
            self.assertTrue(value.isprintable(), value)
        spaced = single_stage_header(_json_response(ROWS, title=f"雨{zero_width}の{chr(0x2060)}日{chr(0x2029)}再会"), {"A"})
        self.assertEqual(spaced["title"], "雨の日 再会")  # zero-width characters vanish; paragraph breaks become a space
        only_marker = single_stage_header(_json_response(ROWS, title="::SOURCE|D1.1"), {"A", "B"})
        self.assertEqual(only_marker["title"], "")  # nothing usable is left: the planning default stays

    def test_the_one_line_format_header_is_read_and_never_becomes_dialogue(self) -> None:
        content = "\n".join(["::TITLE|雨の喫茶店", "::CAST|A|案内役|彩は配信者。", "::CAST|Q|謎|不明", "::OUTLINE|挨拶する。",
                             f"::SOURCE|{SINGLE_STAGE_SOURCE}", "NORMAL|A|こんにちは、今日は雨ですね。||emoji=NONE|rate=1.00|gap=0.70|direction=明るく",
                             f"::SOURCE_END|{SINGLE_STAGE_SOURCE}"])
        header = single_stage_header(content, {"A", "B"})
        self.assertEqual((header["title"], list(header["casts"]), header["outline"]), ("雨の喫茶店", ["A"], ["挨拶する。"]))
        with patch("server.modules.llm_client.openai_stream_text_completion", return_value=content):
            parsed, _ = _generate(_request(), single_stage=True)
        self.assertEqual([line["text"] for line in parsed["lines"]], ["こんにちは、今日は雨ですね。"])
        self.assertEqual(parsed["_single_stage_header"]["title"], "雨の喫茶店")


def _generate(request: DraftRequest, *, single_stage: bool) -> tuple[dict[str, Any], Any]:
    return generate_draft_dialogue(
        request, cast_context=[{"cast": "A", "name": "彩"}, {"cast": "B", "name": "葵"}], plan=single_stage_plan(request),
        chapter={**single_stage_plan(request)["chapters"][0], "beats": [f"{SINGLE_STAGE_SOURCE}|書き切る"],
                 "final_conclusion": True},
        chapter_index=0, requested_characters=300, remaining_characters=300, accepted_dialogue={"lines": []},
        continuity_state="", token_budget=4096, cast_alias_by_id=ALIASES, single_stage=single_stage)


class SchemaContractTests(unittest.TestCase):
    def _contract(self, control: str = "emoji") -> Any:
        request = _request(control=control)
        return _dialogue_contract(request, dialogue_expression(request, ALIASES), cast_alias_by_id=ALIASES,
                                  cast_context=[{"cast": "A", "name": "彩"}], development_ids=[SINGLE_STAGE_SOURCE],
                                  single_stage=True)

    def test_the_header_keys_precede_the_developments_in_every_sent_schema(self) -> None:
        for control in ("emoji", "tags"):
            contract = self._contract(control)
            for strict in (False, True):
                schema = contract.transport_schema(strict)
                self.assertEqual(list(schema["properties"]), ["title", "casts", "outline", "developments"], control)
                self.assertEqual(schema["properties"]["casts"]["items"]["properties"]["cast"]["enum"], ["A", "B"])

    def test_a_truncated_response_keeps_the_closed_lines_and_leaves_the_scene_open(self) -> None:
        text = _json_response(ROWS, complete=True)
        cut = text[:text.index("駅前") + 2]
        records, partial = extract_contract_records(cut, self._contract())
        self.assertTrue(partial)
        self.assertEqual([row["text"] for row in records], ["こんにちは、今日は雨ですね。"])
        self.assertNotIn("source_complete", records[0])

    def test_the_prompt_is_japanese_and_asks_for_the_header_first(self) -> None:
        request = _request()
        expression = dialogue_expression(request, ALIASES)
        for schema in (True, False):
            system = dialogue_system_prompt(request, expression, schema=schema, single_stage=True)
            self.assertIn("構成作家も兼ねて構成と台詞を一回で作る", system)
            self.assertNotEqual(system, dialogue_system_prompt(request, expression, schema=schema))
        self.assertIn("title、casts、outline、developmentsの順", dialogue_system_prompt(request, expression, schema=True, single_stage=True))
        self.assertIn("::TITLE|", dialogue_system_prompt(request, expression, schema=False, single_stage=True))

    def test_a_tags_job_opens_the_single_call_with_the_shared_job_block(self) -> None:
        request = _request(control="tags")
        captured: list[str] = []

        def capture(_request: Any, **kwargs: Any) -> Any:
            captured.append(kwargs["system"])
            raise RuntimeError("captured")

        with patch("server.modules.llm_completion_service.complete_records", side_effect=capture):
            for single_stage in (True, False):
                with self.assertRaises(RuntimeError):
                    _generate(request, single_stage=single_stage)
        block = deps.draft_shared_job_block(request, [{"cast": "A", "name": "彩"}, {"cast": "B", "name": "葵"}])
        self.assertTrue(all(system.startswith(block) for system in captured))


STRUCTURED = {"structuredOutput": {"streaming": {"state": "schema_validated"}, "nonStreaming": {"state": "schema_validated"}},
              "outputTokenLimit": 64000}
LIMIT = 64000


def _row(speaker: str, text: str) -> dict[str, Any]:
    return {"speaker": speaker, "text": text, "tags": None, "base": None, "rate": "1.00", "gap": "0.70", "direction": "自然に"}


def _structured(*texts: str, complete: bool = True, **header: Any) -> str:
    rows = [_row("AB"[index % 2], text) for index, text in enumerate(texts)]
    return json.dumps({**header, "developments": [{"id": SINGLE_STAGE_SOURCE, "lines": rows, "complete": complete}]},
                      ensure_ascii=False)


class JobTests(unittest.TestCase):
    def _run(self, minutes: float, responses: list[str], *, control: str = "tags", cancel_on_call: int = 0,
             ) -> tuple[dict[str, Any], list[dict[str, Any]], Mock]:
        request = DraftRequest(base_url="https://generativelanguage.googleapis.com/v1beta/openai", provider="openai",
                               model="models/test", character_ids=list(ALIASES), target_minutes=minutes,
                               theme="雨の日に見つけた喫茶店を紹介する。", expression_control=control,
                               tag_expressions=control == "tags",
                               cast_settings={cast_id: {"tag_expressions": control == "tags"} for cast_id in ALIASES})
        job_id = f"single-stage-{minutes}-{control}-{len(responses)}-{cancel_on_call}"
        deps.DRAFT_JOBS[job_id] = {"id": job_id, "status": "planning", "startedAt": 0, "cancelRequested": False,
                                   "chunks": [], "appendedLines": 0, "estimatedSeconds": 0}
        sent: list[dict[str, Any]] = []

        def post(_endpoint: Any, *, body: Any, **_kwargs: Any) -> Any:
            payload = json.loads(body)
            sent.append(payload)
            if len(sent) == cancel_on_call:
                deps.DRAFT_JOBS[job_id]["cancelRequested"] = True
            content = responses[min(len(sent), len(responses)) - 1]
            usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
            if payload["stream"]:
                event = {"choices": [{"delta": {"content": content}, "finish_reason": "stop"}], "usage": usage}
                raw = f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n".encode()
            else:  # the planning call of a longer draft
                raw = json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                                  "usage": usage}).encode()
            response = io.BytesIO(raw)
            response.status = 200
            response.headers = {"content-type": "text/event-stream" if payload["stream"] else "application/json"}
            return Mock(), response

        try:
            with tempfile.TemporaryDirectory() as directory, \
                    patch("server.modules.workspace.draft_debug_directory", return_value=Path(directory)), \
                    patch("server.modules.common.openai_http_post", side_effect=post), \
                    patch("server.modules.llm_registry_metadata.resolve_llm_capabilities", return_value=STRUCTURED), \
                    patch("server.modules.draft_single_stage.is_anthropic_base_url", return_value=True), \
                    patch("server.modules.llm_registry_metadata.record_llm_usage"), \
                    patch("server.modules.workspace.record_draft_yield", return_value=1.0), \
                    patch("server.modules.project_repository.read_project", return_value={"title": "", "scenes": []}), \
                    patch("server.modules.project_repository.write_project") as save:
                deps.run_draft_job(job_id, request, CHARACTERS)
            return dict(deps.DRAFT_JOBS[job_id]), sent, save
        finally:
            deps.DRAFT_JOBS.pop(job_id, None)

    def test_a_one_minute_draft_makes_one_call_and_takes_its_title_and_introductions(self) -> None:
        body = _structured("こんにちは、雨の日の配信へようこそ。", "今日は駅前の喫茶店の話をするよ。",
                           "窓際の席から雨の音がよく聞こえたんだ。", "それは落ち着きそうだね、また行こう。", **HEADER)
        job, sent, save = self._run(1, [body])
        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(len(sent), 1)
        self.assertEqual(job["llmCallCount"], 1)
        self.assertEqual(job["title"], "雨の喫茶店")
        self.assertEqual((job["plannedDevelopments"], job["detailPlanningCalls"]), (1, 0))
        self.assertIn("構成作家も兼ねて", sent[0]["messages"][0]["content"])
        self.assertEqual(list(sent[0]["response_format"]["json_schema"]["schema"]["properties"])[:3],
                         ["title", "casts", "outline"])
        saved = json.dumps(save.call_args.args[0] if save.call_args.args else save.call_args.kwargs, ensure_ascii=False)
        self.assertIn("彩は喫茶店を見つけた配信者。", saved)

    def test_an_unfinished_scene_continues_once_as_an_ordinary_dialogue_call_with_the_outline(self) -> None:
        first = _structured("こんにちは、雨の日の配信へようこそ。", complete=False, **HEADER)
        second = _structured("駅前の喫茶店は窓際が特等席だったよ。", "じゃあ次は二人で行こうね。")
        job, sent, _save = self._run(1, [first, second])
        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(len(sent), 2)
        self.assertNotIn("構成作家も兼ねて", sent[1]["messages"][0]["content"])
        self.assertNotIn("title", sent[1]["response_format"]["json_schema"]["schema"]["properties"])
        self.assertIn("次の約束で締める。", sent[1]["messages"][1]["content"])
        self.assertEqual(job["title"], "雨の喫茶店")
        self.assertGreaterEqual(job["appendedLines"], 3)

    def test_cancelling_during_the_single_call_adds_nothing(self) -> None:
        body = _structured("こんにちは、雨の日の配信へようこそ。", "今日は駅前の喫茶店の話をするよ。", **HEADER)
        job, sent, save = self._run(1, [body], cancel_on_call=1)
        self.assertEqual(job["status"], "cancelled", job)
        self.assertEqual(len(sent), 1)
        self.assertIn("構成作家も兼ねて", sent[0]["messages"][0]["content"])  # the cancelled call was the single-stage one
        self.assertFalse(save.called)

    def test_a_five_minute_draft_on_the_measured_route_starts_with_the_single_call(self) -> None:
        body = _structured("こんにちは、雨の日の配信へようこそ。", "今日は駅前の喫茶店の話をするよ。", **HEADER)
        _job, sent, _save = self._run(5, [body])
        self.assertIn("構成作家も兼ねて", sent[0]["messages"][0]["content"])
        self.assertFalse(any("scena-draft-plan-hierarchical-v2" in body["messages"][0]["content"] for body in sent))

    def test_longer_and_unmeasured_drafts_still_plan_first(self) -> None:
        for minutes, control in ((6, "tags"), (1, "emoji")):
            _job, sent, _save = self._run(minutes, ['{"records":[]}'], control=control)
            self.assertGreaterEqual(len(sent), 2, (minutes, control))
            self.assertIn("scena-draft-plan-hierarchical-v2", sent[0]["messages"][0]["content"])
            self.assertNotIn("構成作家も兼ねて", sent[1]["messages"][0]["content"])

if __name__ == "__main__":
    unittest.main()
