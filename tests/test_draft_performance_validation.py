from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest


from server.app import (
    estimated_draft_seconds,
    remove_repeated_draft_dialogue,
    remove_repeated_draft_blocks,
    resequence_draft_dialogue,
)


class DraftPerformanceValidationTests(unittest.TestCase):
    def test_nonconsecutive_dramatic_silence_has_no_global_occurrence_cap(self) -> None:
        dialogue = {
            "lines": [
                {"line_id": "L1", "character_id": "cast-b", "text": "……。"},
                {"line_id": "L2", "character_id": "cast-a", "text": "まだ考えています。"},
                {"line_id": "L3", "character_id": "cast-b", "text": "……。"},
            ]
        }
        filtered, discarded = remove_repeated_draft_dialogue(
            dialogue,
            ["……。", "途中の台詞です。", "……。", "別の台詞です。", "……。", "……。"],
        )
        self.assertEqual(discarded, 0)
        self.assertEqual(
            [line["text"] for line in filtered["lines"]],
            ["……。", "まだ考えています。", "……。"],
        )

    def test_repeated_text_is_kept_for_distinct_members_of_one_integrated_cue(self) -> None:
        cue = {"cue": "SIM:S1"}
        dialogue = {"lines": [
            {"character_id": "cast-a", "text": "ありがとうございましたー！！", "integrated_direction": cue},
            {"character_id": "cast-b", "text": "ありがとうございましたー！！", "integrated_direction": cue},
        ]}
        filtered, discarded = remove_repeated_draft_dialogue(dialogue, [])
        self.assertEqual(discarded, 0)
        self.assertEqual(len(filtered["lines"]), 2)

    def test_repeated_dialogue_block_removes_only_the_later_copy(self) -> None:
        original = [
            {"character_id": "cast-a", "text": "ぼくはこのカフェの看板犬なんだよ。"},
            {"character_id": "cast-b", "text": "どうして看板犬になったの？"},
            {"character_id": "cast-a", "text": "このテラスが好きだからだよ。"},
        ]
        dialogue = {"lines": [*original, {"character_id": "cast-b", "text": "じゃあ、日向ぼっこしよう。"}, *original]}
        filtered, discarded = remove_repeated_draft_blocks(dialogue, [])
        self.assertEqual(discarded, 3)
        self.assertEqual(
            [line["text"] for line in filtered["lines"]],
            [line["text"] for line in dialogue["lines"][:4]],
        )

    def test_short_acknowledgement_block_is_not_removed(self) -> None:
        dialogue = {"lines": [
            {"character_id": "cast-a", "text": "うん。"},
            {"character_id": "cast-b", "text": "は？"},
            {"character_id": "cast-a", "text": "うん。"},
            {"character_id": "cast-a", "text": "うん。"},
            {"character_id": "cast-b", "text": "は？"},
            {"character_id": "cast-a", "text": "うん。"},
        ]}
        filtered, discarded = remove_repeated_draft_blocks(dialogue, [])
        self.assertEqual(discarded, 0)
        self.assertEqual(filtered, dialogue)

    def test_dialogue_ids_are_resequenced_after_filtering(self) -> None:
        dialogue = {
            "lines": [
                {"line_id": "C001L001", "character_id": "cast-a", "text": "一行目。"},
                {"line_id": "C001L003", "character_id": "cast-b", "text": "三行目だった台詞。"},
            ]
        }
        resequence_draft_dialogue(dialogue, 0)
        self.assertEqual(
            [line["line_id"] for line in dialogue["lines"]],
            ["C001L001", "C001L002"],
        )

    def test_duration_uses_authored_rate_and_gap(self) -> None:
        scenes = [
            {
                "lines": [
                    {
                        "text": "あ" * 11,
                        "speechRate": 1.0,
                        "gapSeconds": 1.5,
                    }
                ]
            }
        ]
        self.assertEqual(estimated_draft_seconds(scenes), 2.0)

    def test_duration_tolerates_blank_fallback_gap(self) -> None:
        scenes = [{"lines": [{"text": "あ" * 11, "speechRate": "", "gapSeconds": ""}]}]
        self.assertEqual(estimated_draft_seconds(scenes), 2.0)
