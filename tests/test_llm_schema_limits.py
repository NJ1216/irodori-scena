"""Provider schema limits for every record contract that strict transports send.

Anthropic structured outputs allow at most 16 properties that use anyOf or a type list and 24 optional
properties per schema; a request over a limit is a 400 with no fallback to the unconstrained path, so a
contract that grows past one fails here first."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from types import SimpleNamespace

import server.app  # noqa: F401
from server.modules import anthropic_messages as anthropic
from server.modules.ai_direction_response import _direction_contract
from server.modules.cast_context_cache import _summary_contract
from server.modules.draft_dialogue import _dialogue_contract
from server.modules.draft_dialogue_prompt import DialogueExpression
from server.modules.image_prompt_suggestions import custom_field_contract
from server.modules.profile_relation_resolver import relation_record_contract
from server.modules.suggestions import _voice_design_contract
from server.registry import deps

UNION_LIMIT = 16
OPTIONAL_LIMIT = 24
VOICE_FIELDS = {"AGE", "GENDER", "PITCH", "QUALITY", "STYLE", "NOTES", "BASELINE_TEXT", "NORMAL_TEXT",
                "JOY_TEXT", "ANGER_TEXT", "SORROW_TEXT", "DELIGHT_TEXT"}


def _walk(node, path, found):
    if not isinstance(node, dict):
        return
    for name, spec in (node.get("properties") or {}).items():
        if isinstance(spec, dict) and (isinstance(spec.get("type"), list) or "anyOf" in spec):
            found["union"].add(f"{path}.{name}")
        if name not in set(node.get("required") or []):
            found["optional"].add(f"{path}.{name}")
        _walk(spec, f"{path}.{name}", found)
    items = node.get("items")
    if isinstance(items, dict):
        if "anyOf" in items:
            found["union"].add(f"{path}[]")
        _walk(items, f"{path}[]", found)
    for index, branch in enumerate(node.get("anyOf") or []):
        _walk(branch, f"{path}|{index}", found)


def limits(schema) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {"union": set(), "optional": set()}
    _walk(anthropic._schema(schema), "$", found)
    return found


def _dialogue(tags: bool, cues: bool, base: bool):
    field = "tags" if tags else "emoji"
    expression = DialogueExpression(tags_job=tags, wording={"field": field}, field=field, enabled_by_alias={},
                                    allowed_emojis=set(), tag_kinds=frozenset(), base_field=base)
    request = SimpleNamespace(simultaneous_cues=cues, expression_control="tags" if tags else "emoji")
    return _dialogue_contract(request, expression, cast_alias_by_id={"c1": "A", "c2": "B"},
                              cast_context=[{"cast": "A", "name": "x"}], development_ids=["D1", "D2"])


def contracts() -> dict[str, object]:
    rows = [{"alias": f"L{i}", "text": "あ", "stage": ""} for i in range(1, 6)]
    result: dict[str, object] = {"instruction": deps.instruction_contract()}
    for tags in (False, True):
        result[f"assistant-line tags={tags}"] = deps.assistant_line_contract(tags)
        result[f"draft-planning tags={tags}"] = deps.draft_plan_contract({"A", "B", "C"}, tags=tags)
        for mode in ("emoji", "tags"):
            for cues in (False, True):
                result[f"ai-direction {mode} cues={cues}"] = _direction_contract(rows, mode, cues)
        for cues in (False, True):
            for base in ((False, True) if tags else (False,)):
                result[f"draft-dialogue tags={tags} cues={cues} base={base}"] = _dialogue(tags, cues, base)
    result["voice-design"] = _voice_design_contract(VOICE_FIELDS)
    result["cast-context-summary"] = _summary_contract({"A", "B"})
    result["cast-relations"] = relation_record_contract([{"id": "r1", "missing_relation_fields": ["relationship"]}], {"r1": {}})
    result["image-prompt"] = custom_field_contract({"accessory": "ティアラ"})
    return result


class ProviderSchemaLimitTests(unittest.TestCase):
    def test_every_strict_schema_stays_within_the_anthropic_union_and_optional_limits(self) -> None:
        for name, contract in contracts().items():
            with self.subTest(contract=name):  # Anthropic is a strict transport; Ollama's relaxed schema never reaches it
                found = limits(contract.transport_schema(True))
                self.assertLessEqual(len(found["union"]), UNION_LIMIT, sorted(found["union"]))
                self.assertLessEqual(len(found["optional"]), OPTIONAL_LIMIT, sorted(found["optional"]))

    def test_optional_field_schemas_stay_within_the_anthropic_limits(self) -> None:
        for name, contract in contracts().items():
            with self.subTest(contract=name):
                found = limits(contract.transport_schema(True, True))
                self.assertLessEqual(len(found["union"]), UNION_LIMIT, sorted(found["union"]))
                self.assertLessEqual(len(found["optional"]), OPTIONAL_LIMIT, sorted(found["optional"]))

    def test_strict_schemas_require_every_property(self) -> None:
        for name, contract in contracts().items():
            with self.subTest(contract=name):
                self.assertEqual(limits(contract.transport_schema(True))["optional"] - set(), set(), name)


class SchemaLimitFallbackTests(unittest.TestCase):
    MESSAGES = ("Schema is too complex for compilation.",
                "Too many parameters with union types: 17 (limit 16) in output_config.format")

    def test_an_anthropic_schema_limit_400_falls_back_to_the_unconstrained_path(self) -> None:
        from unittest.mock import patch
        from server.modules import llm_completion_service as service
        request = SimpleNamespace(provider="openai", base_url="https://api.anthropic.com/v1", model="claude-sonnet-5-5")
        for message in self.MESSAGES:
            body = '{"type":"error","error":{"type":"invalid_request_error","message":"' + message + '"}}'
            failure = deps.classify_http_failure(400, body)
            with self.subTest(message=message), \
                    patch.object(service, "_schema_enabled", return_value=True), \
                    patch.object(service, "_structured_content", side_effect=failure), \
                    patch.object(service, "_legacy_records", return_value="legacy-result") as legacy, \
                    patch.object(service, "reserve_retry"):
                recorded = []
                original = deps.set_structured_output_state
                deps.set_structured_output_state = lambda *args, **kwargs: recorded.append(kwargs)
                try:
                    result = service.complete_records(request, contract=deps.instruction_contract(), system="S",
                                                      user={}, max_tokens=10)
                finally:
                    deps.set_structured_output_state = original
            self.assertEqual(result, "legacy-result")
            self.assertEqual(recorded[0]["state"], "unsupported")
            legacy.assert_called_once()


if __name__ == "__main__":
    unittest.main()
