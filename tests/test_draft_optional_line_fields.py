"""AI draft v5 dialogue on Anthropic: optional line fields instead of a null for every empty one.

Recorded Claude Sonnet 5.5 jobs (2026-12-11) wrote every line as
{"speaker":..,"text":..,"tags":..,"base":null,"rate":null,"gap":null,"direction":null,"cue":null}: the strict schema
required every key, so about a quarter of the output tokens were null fields. Anthropic accepts optional properties;
a missing field must be read exactly like null, with partial acceptance unchanged.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import re
import unittest
from types import SimpleNamespace

from test_draft_append_only_prompt import _send
from test_llm_prompt_cache import DRAFT_ALIASES, _draft_request
from test_llm_schema_limits import OPTIONAL_LIMIT, UNION_LIMIT, _dialogue, limits
from server.modules.draft_dialogue import _schema_dialogue
from server.modules.draft_dialogue_prompt import KEPT_LINE_FIELDS, dialogue_expression, dialogue_system_prompt
from server.modules.llm_completion_service import optional_fields_transport
from server.modules.llm_contracts import extract_contract_records, merge_record_fields

NULL_FIELD = re.compile(r',"(tags|base|rate|gap|direction|cue)":null')
# The shape of a recorded line (texts replaced); the third has a prohibited emoji, the fourth no text.
RECORDED_SHAPE = [
    {"speaker": "A", "text": "少しだけ庭へ出てみませんか。", "tags": "gentle@line_start", "base": None, "rate": "0.95",
     "gap": "0.60", "direction": "穏やかに誘う", "cue": None},
    {"speaker": "B", "text": "いいですね。", "tags": None, "base": None, "rate": None, "gap": None, "direction": None,
     "cue": None},
    {"speaker": "A", "text": "花が咲いていますよ😊", "tags": None, "base": None, "rate": None, "gap": None,
     "direction": "嬉しそうに", "cue": None},
    {"speaker": "B", "tags": None, "base": None, "rate": None, "gap": None, "direction": None, "cue": None},
    {"speaker": "B", "text": "本当だ、きれいです。", "tags": "surprised@line_start", "base": None, "rate": None,
     "gap": None, "direction": None, "cue": None},
]


def _content(lines: list[dict]) -> str:
    return json.dumps({"developments": [{"id": "D1", "lines": lines, "complete": True}]}, ensure_ascii=False,
                      separators=(",", ":"))


def _parse(contract, content: str):
    raw, partial = extract_contract_records(content, contract)
    records, _ = merge_record_fields(raw, contract)
    return _schema_dialogue(tuple(records), tags=True)["lines"], partial


class OptionalSchemaTests(unittest.TestCase):
    def test_anthropic_gets_optional_non_null_line_fields_and_others_keep_every_key(self) -> None:
        for cues in (False, True):
            with self.subTest(cues=cues):
                contract = _dialogue(True, cues, True)
                optional = contract.transport_schema(True, True)
                line = optional["properties"]["developments"]["items"]["properties"]["lines"]["items"]
                strict = contract.transport_schema(True)["properties"]["developments"]["items"]["properties"]
                strict_line = strict["lines"]["items"]
                self.assertEqual(line["required"], ["speaker", "text", *KEPT_LINE_FIELDS])
                # The usually filled fields stay required and nullable exactly as in the strict schema.
                self.assertEqual({key: line["properties"][key] for key in KEPT_LINE_FIELDS},
                                 {key: strict_line["properties"][key] for key in KEPT_LINE_FIELDS})
                omitted = [key for key in line["properties"] if key not in line["required"]]
                # No base key is sent since 2026-12-11 (the line-start tag is the base).
                self.assertEqual(omitted, ["gap", *(["cue"] if cues else [])])
                self.assertEqual({key: line["properties"][key] for key in omitted},
                                 {key: {"type": "string"} for key in omitted})
                found = limits(optional)
                self.assertLessEqual(len(found["optional"]), OPTIONAL_LIMIT)
                self.assertLessEqual(len(found["union"]), UNION_LIMIT)
                self.assertEqual(strict_line["required"], list(strict_line["properties"]))
        emoji = _dialogue(False, True, False)
        self.assertEqual(emoji.transport_schema(True, True), emoji.transport_schema(True))

    def test_only_the_official_anthropic_endpoint_leaves_fields_optional(self) -> None:
        cases = {("openai", "https://api.anthropic.com/v1"): True, ("openai", "https://api.anthropic.com"): True,
                 ("openai", "https://api.openai.com/v1"): False, ("openai", "http://192.168.1.5:8080/v1"): False,
                 ("ollama", "http://127.0.0.1:11434"): False}
        for (provider, base_url), expected in cases.items():
            with self.subTest(base_url=base_url):
                self.assertIs(optional_fields_transport(SimpleNamespace(provider=provider, base_url=base_url)),
                              expected)

    def test_the_anthropic_request_and_prompt_ask_to_omit_empty_fields(self) -> None:
        body = _send("tags", ("D2.1",), 0)
        line = body["output_config"]["format"]["schema"]["properties"]["developments"]["items"]["properties"][
            "lines"]["items"]
        self.assertEqual(line["required"], ["speaker", "text", *KEPT_LINE_FIELDS])
        system = body["system"][0]["text"]
        self.assertIn("各発話はspeaker、text、tags、rate、directionを必ず持ち、値のない項目はnullにする。", system)
        self.assertIn("gapは提案する値がある場合だけ書き、値がない場合はプレースホルダーを書かずに省略する。", system)
        self.assertNotIn("base、gap", system)
        example = json.loads(system.split("例: ")[-1].splitlines()[0])
        for example_line in example["developments"][0]["lines"]:
            self.assertTrue(set(KEPT_LINE_FIELDS) <= set(example_line), example_line)
            self.assertFalse({"base", "gap", "cue"} & {key for key, value in example_line.items() if value is None})
        request = _draft_request("tags").model_copy(update={"base_url": "https://api.openai.com/v1"})
        openai = dialogue_system_prompt(request, dialogue_expression(request, DRAFT_ALIASES), schema=True)
        self.assertIn("値のない項目はnullにする。", openai)


class OmittedFieldParsingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.contract = _dialogue(True, True, True)
        self.with_nulls = _content(RECORDED_SHAPE)
        self.omitted = NULL_FIELD.sub("", self.with_nulls)

    def test_omitted_fields_are_read_exactly_like_null(self) -> None:
        self.assertNotIn("null", self.omitted)
        lines, partial = _parse(self.contract, self.omitted)
        self.assertEqual((lines, partial), _parse(self.contract, self.with_nulls))
        self.assertEqual([line["text"] for line in lines], [
            "少しだけ庭へ出てみませんか。", "いいですね。", "花が咲いていますよ", "本当だ、きれいです。"])
        self.assertEqual(lines[0]["integrated_direction"],
                         {"tags": "gentle@line_start", "rate": "0.95", "gap": "0.60", "direction": "穏やかに誘う"})
        self.assertNotIn("integrated_direction", lines[1])

    def test_a_truncated_slim_response_keeps_its_complete_lines(self) -> None:
        for content in (self.omitted, self.with_nulls):
            with self.subTest(nulls="null" in content):
                cut = content[:content.index("花が咲いて") + 3]
                lines, partial = _parse(self.contract, cut)
                self.assertTrue(partial)
                self.assertEqual([line["text"] for line in lines], ["少しだけ庭へ出てみませんか。", "いいですね。"])
        self.assertEqual(_parse(self.contract, self.omitted[:self.omitted.index("花が咲いて")]),
                         _parse(self.contract, self.with_nulls[:self.with_nulls.index("花が咲いて")]))



# Claude Sonnet 5.5, 5 minutes, after every line field became optional (job f997228cd54c, dialogue-02, 2026-12-11):
# half of these lines carry no direction. With every key required (job 7b27dd4c44e1) all 39 lines had one; with all
# optional only 26 of 41 did (92 of 283 in the 30-minute job db22de62b85d).
RECORDED_OPTIONAL_LINES = [
    {"speaker": "A", "text": "どうぞ、召し上がれ。白桃の香り、やっぱり好きです。", "tags": "gentle@line_start",
     "direction": "静かに微笑みながら"},
    {"speaker": "B", "text": "では、いただきます。ん、甘い。ことはさんは、最近何か新しい発見はありましたか。"},
    {"speaker": "A", "text": "ええ。夜風が、季節ごとに違う匂いを運ぶことに気づいたのです。昔は、ただ冷たいだけだと思っておりました。",
     "tags": "wistful@夜風が"},
    {"speaker": "A", "text": "それから、お茶の淹れ方も。湯を少し冷ましてから注ぐと、渋みが丸くなるのですよ。",
     "tags": "cheerful@line_start", "direction": "小さな自慢を込めて"},
]


class RecordedDirectionDropTests(unittest.TestCase):
    def test_the_recorded_lines_without_direction_are_kept_and_direction_is_now_required(self) -> None:
        contract = _dialogue(True, False, True)
        lines, _partial = _parse(contract, _content(RECORDED_OPTIONAL_LINES))
        self.assertEqual([line["text"] for line in lines], [line["text"] for line in RECORDED_OPTIONAL_LINES])
        self.assertEqual([line.get("integrated_direction", {}).get("direction") for line in lines],
                         ["静かに微笑みながら", None, None, "小さな自慢を込めて"])
        line = contract.transport_schema(True, True)["properties"]["developments"]["items"]["properties"]["lines"]
        self.assertIn("direction", line["items"]["required"])


if __name__ == "__main__":
    unittest.main()
