"""Repetition penalties of AI draft dialogue: the request bodies per transport and the recorded runaway they target.

The fixture is one recorded dialogue call replayed with its own request body: without any repetition control (A0, the
sampling the app recorded) Gemma 4 26B-A4B ran into a 「……。」 loop; with presence/frequency 0.3 (A2) the same call and
seed did not (docs/notes/inference-findings.md, "Repetition penalties for AI draft dialogue")."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import dataclasses
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import server.app  # noqa: F401
from server.registry import deps
from server.modules import llm_completion_service as service
from server.modules import ollama_native

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "draft-26b-repetition-penalty-replay.json").read_text("utf-8"))
PENALTIES = {"presence_penalty": 0.3, "frequency_penalty": 0.3}
CARD = {"thinking": False}
LOCAL_RUNTIME = SimpleNamespace(provider="openai", base_url="http://127.0.0.1:18080/v1", model="gemma", api_key="k")
CONTENT = '{"records":[{"field":"instruction","value":"x"}]}'


def _request(provider: str, base_url: str = "") -> SimpleNamespace:
    return SimpleNamespace(provider=provider, base_url=base_url, model="gemma", api_key="")


def _contract(name: str):
    return dataclasses.replace(deps.instruction_contract(), name=name)


class RecordedRunawayTests(unittest.TestCase):
    def test_recorded_runaway_is_the_unpenalised_call_and_the_penalised_replay_is_not(self) -> None:
        arms = FIXTURE["arms"]
        self.assertEqual(FIXTURE["recordedSampling"], arms["A0"]["sampling"])
        self.assertFalse(set(PENALTIES) & set(FIXTURE["recordedSampling"]))
        self.assertIn("12回連続", deps.draft_dialogue_loop_reason(arms["A0"]["output"]) or "")
        self.assertIsNone(deps.draft_dialogue_loop_reason(arms["A2"]["output"]))
        self.assertEqual(arms["A2"]["sampling"], {**FIXTURE["recordedSampling"], **PENALTIES})


class DraftDialogueRequestBodyTests(unittest.TestCase):
    def send(self, logical: SimpleNamespace, feature: str, resolved: SimpleNamespace | None = None) -> dict:
        sent: dict = {}

        def stream(request, *, endpoint, payload, **kwargs):
            sent.update(payload)
            return CONTENT, 10

        def ollama(request, *, sampling, **kwargs):
            sent["options"] = sampling
            return CONTENT, 10

        overrides = dict(
            resolve_logical_llm_request=lambda r: logical,
            resolve_local_llm_request=lambda r: resolved or logical,
            resolve_llm_settings=lambda *a: CARD, openai_stream_response=stream, ollama_native_completion=ollama,
            prepare_draft_llm_call=lambda *a, **k: k.get("max_tokens", 100),
            validate_external_call_context=lambda **k: None,
            begin_llm_observation=lambda *a, **k: {"startedAt": 0, "model": "m"},
            finish_llm_observation=lambda *a, **k: None, apply_ollama_context=lambda *a, **k: None,
        )
        originals = {name: getattr(deps, name) for name in overrides}
        for name, value in overrides.items():
            setattr(deps, name, value)
        try:
            with patch.object(service, "_schema_enabled", return_value=True):
                deps.complete_records(logical, contract=_contract(feature), system="S", user={"a": 1},
                                      max_tokens=100, temperature=0.8, stream=True)
        finally:
            for name, value in originals.items():
                setattr(deps, name, value)
        return sent

    def test_builtin_runtime_sends_the_penalties_and_keeps_the_temperature(self) -> None:
        sent = self.send(_request("scena-local", "http://scena.local/v1"), "draft-dialogue", LOCAL_RUNTIME)
        self.assertEqual({key: sent.get(key) for key in ("temperature", *PENALTIES)}, {"temperature": 0.8, **PENALTIES})
        self.assertNotIn("repeat_penalty", sent)

    def test_ollama_options_carry_the_penalties(self) -> None:
        sent = self.send(_request("ollama", "http://127.0.0.1:11434"), "draft-dialogue")
        self.assertEqual(sent["options"], {"temperature": 0.8, **PENALTIES})
        original = deps.active_draft_capability_profile
        deps.active_draft_capability_profile = lambda: {"effectiveContext": 16384}
        try:
            body = ollama_native._payload(_request("ollama", "http://127.0.0.1:11434"), system="S", user={},
                                          max_tokens=100, sampling=sent["options"], stream=True)
        finally:
            deps.active_draft_capability_profile = original
        self.assertEqual({key: body["options"][key] for key in PENALTIES}, PENALTIES)

    def test_planning_and_direction_are_unchanged(self) -> None:
        for feature in ("draft-planning", "ai-direction"):
            with self.subTest(feature=feature):
                sent = self.send(_request("scena-local", "http://scena.local/v1"), feature, LOCAL_RUNTIME)
                self.assertFalse(set(PENALTIES) & set(sent))

    def test_generic_openai_compatible_and_cloud_endpoints_are_unchanged(self) -> None:
        for base_url in ("http://192.168.1.20:8080/v1", "https://api.openai.com/v1"):
            with self.subTest(base_url=base_url):
                sent = self.send(_request("openai", base_url), "draft-dialogue")
                self.assertFalse(set(PENALTIES) & set(sent))
                self.assertEqual(sent["temperature"], 0.8)

    def test_anthropic_still_sends_no_sampling(self) -> None:
        resolved = deps.resolve_sampling_settings(_request("openai", "https://api.anthropic.com/v1"), 0.8,
                                                  feature="draft-dialogue")
        self.assertEqual(resolved, {})


if __name__ == "__main__":
    unittest.main()
