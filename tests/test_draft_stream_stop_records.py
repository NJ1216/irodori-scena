"""A dialogue stream the app stopped or lost keeps every field the model wrote (recorded 2026-12-11).

Fixture: ai_job_9eada5497b15 dialogue-02 (gemma4:12b-mlx, Ollama, JSON schema), the received text with ten ordinary
middle lines removed. The stream was stopped as a two-line exchange loop; the app had kept each line as first
published (speaker and text only), so 27 lines lost their tags, rate, gap and direction.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules.draft_stream_recovery import cut_repeated_exchange, without_object_break
from server.modules.partial_json import extract_source_lines
from server.registry import deps

RECORDED = (Path(__file__).parent / "fixtures" / "v5-draft-dialogue-loop-stop-fields.txt").read_text(encoding="utf-8")


def _generate(native) -> tuple[dict[str, Any], str | None]:
    request = deps.DraftRequest(base_url="http://127.0.0.1:11434/v1", model="gemma4:12b-mlx", provider="ollama",
                                character_ids=["a", "b"], target_minutes=5, theme="再会", expression_control="tags",
                                simultaneous_cues=True)
    with tempfile.TemporaryDirectory() as directory, \
            patch("server.modules.ollama_native.ollama_native_completion", native):
        return deps.generate_draft_dialogue(
            request, cast_context=[{"cast": "A", "name": "a"}, {"cast": "B", "name": "b"}],
            plan={"story_bible": "", "chapters": []}, chapter={"title": "章", "beats": ["D1.2|再会"]},
            chapter_index=0, requested_characters=516, remaining_characters=1032, accepted_dialogue={"lines": []},
            continuity_state="", completion_ledger={"completed_sources": [], "completed_chapters": [],
                                                    "confirmed_closing_states": []},
            token_budget=8192, cast_alias_by_id={"a": "A", "b": "B"}, debug_response_path=Path(directory) / "d.txt")


def _streamed(text: str, *, fail: BaseException | None = None):
    def native(_request, *, on_progress=None, **_kwargs):
        for end in range(20, len(text) + 20, 20):  # a token stream: each line first appears without its fields
            on_progress(text[:end])
        if fail:
            raise fail
        return text, None
    return native


def _recorded_lines(text: str) -> list[dict[str, Any]]:
    rows, _ = extract_source_lines(text, ["D1.2"])
    return rows


class LoopStopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parsed, self.reason = _generate(_streamed(RECORDED))
        self.lines = self.parsed["lines"]

    def test_the_recorded_loop_stops_the_stream(self) -> None:
        self.assertIn("2発話", self.reason)
        self.assertTrue(self.parsed["_partial"])

    def test_every_kept_line_keeps_the_fields_the_model_wrote(self) -> None:
        written = {(row["speaker"], row["text"], row["direction"].removesuffix("},{")): row
                   for row in _recorded_lines(RECORDED)}
        for line in self.lines:
            values = line["integrated_direction"]
            self.assertEqual({"rate", "gap", "direction"} - set(values), set(), line["text"])
            row = written[(line["character_id"], line["text"], values["direction"])]
            self.assertEqual((values["rate"], values["gap"]), (row["rate"], row["gap"]))

    def test_the_object_break_is_stripped_and_its_cue_dropped(self) -> None:
        proud = next(line for line in self.lines if line["text"].startswith("いいえ、本当に"))
        self.assertEqual(proud["integrated_direction"]["direction"], "誇らしげに。")
        self.assertTrue(all("},{" not in json.dumps(line, ensure_ascii=False) for line in self.lines))
        self.assertTrue(all("cue" not in line.get("integrated_direction", {}) for line in self.lines))

    def test_the_loop_keeps_one_round_and_no_line_is_merged_away(self) -> None:
        speakers = [line["character_id"] for line in self.lines]
        self.assertTrue(all(left != right for left, right in zip(speakers, speakers[1:])), speakers)  # as written
        pairs = [(line["character_id"], line["text"]) for line in self.lines]
        self.assertEqual(pairs[-2:], [("B", "……。"), ("A", "……、はい。")])  # the first round of the loop
        self.assertNotEqual(pairs[-4:-2], pairs[-2:])
        self.assertEqual(pairs.count(("A", "……。")), 6)  # repeated silences before the loop are lines, not merged


class InterruptionTests(unittest.TestCase):
    def test_an_interrupted_stream_keeps_closed_fields_and_drops_the_unfinished_line(self) -> None:
        cut = RECORDED.index('"direction":"確信を持って')  # the next line's direction is still open
        parsed, reason = _generate(_streamed(RECORDED[:cut + 12], fail=ConnectionError("reset")))
        self.assertEqual(reason, "stream interrupted: ConnectionError")
        last = parsed["lines"][-1]
        self.assertTrue(last["text"].startswith("はい。あなたが語る"))
        self.assertNotIn("direction", last["integrated_direction"])  # never completed
        self.assertEqual(last["integrated_direction"]["rate"], "1.05")
        self.assertTrue(all("direction" in line["integrated_direction"] for line in parsed["lines"][:-1]))


class RecordRuleTests(unittest.TestCase):
    def test_a_broken_field_keeps_its_text_and_drops_what_followed_it(self) -> None:
        record = {"speaker": "A", "text": "台詞", "rate": "1.0", "direction": "誇らしげに。},{ ", "cue": "SIM:S1",
                  "source": "D1.2"}
        self.assertEqual(without_object_break(record),
                         {"speaker": "A", "text": "台詞", "rate": "1.0", "direction": "誇らしげに。", "source": "D1.2"})

    def test_a_cue_written_before_the_break_and_ordinary_fields_stay(self) -> None:
        record = {"speaker": "A", "text": "せーの", "cue": "SIM:S1", "direction": "},{"}
        self.assertEqual(without_object_break(record), {"speaker": "A", "text": "せーの", "cue": "SIM:S1"})
        plain = {"speaker": "A", "text": "{そのまま}", "direction": "静かに。"}
        self.assertEqual(without_object_break(plain), plain)

    def test_only_a_repeating_tail_is_cut(self) -> None:
        def rows(*pairs):
            return [{"source": "D1", "speaker": speaker, "text": text} for speaker, text in pairs]
        echo = rows(("A", "はい。"), ("B", "本当？"), ("A", "はい。"), ("B", "続けて。"))
        self.assertEqual(cut_repeated_exchange(echo), echo)
        loop = rows(("A", "前"), ("B", "x"), ("A", "y"), ("B", "x"), ("A", "y"), ("B", "x"))
        self.assertEqual(cut_repeated_exchange(loop), loop[:3])


if __name__ == "__main__":
    unittest.main()
