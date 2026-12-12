from __future__ import annotations

import scena_test_isolation  # noqa: F401
import server.app  # noqa: F401  (registers the backend dependencies these modules read)
import unittest

from server.draft_protocol import parse_dialogue_protocol
from server.modules.dialogue_text_hygiene import strip_invisible_characters, strip_reasoning_wrappers

SUFFIX = "||emoji=NONE|rate=1.00|gap=0.70|direction=NONE|cue=NONE"
ALLOWED = {"A", "B", "c1", "c2"}
ALIASES = {"A": "c1", "B": "c2"}


def parse(raw: str, mode: str = "emoji") -> list[dict]:
    return parse_dialogue_protocol(raw, allowed_speakers=ALLOWED, speaker_aliases=ALIASES, expression_control=mode)["lines"]


class SeparatorToleranceTests(unittest.TestCase):
    def test_single_bar_before_the_fields_keeps_them_out_of_the_spoken_text(self) -> None:
        for mode in ("emoji", "tags"):
            for raw in (
                "NORMAL|A|こんにちは。|emoji=NONE|rate=1.00|gap=0.70|direction=笑顔で|cue=NONE",
                "A|こんにちは。|emoji=NONE|rate=1.00|gap=0.70|direction=笑顔で|cue=NONE",
                "NORMAL|A|こんにちは。｜rate=1.00｜gap=0.70｜direction=笑顔で",
            ):
                with self.subTest(mode=mode, raw=raw):
                    line = parse(raw, mode)[0]
                    self.assertEqual(line["text"], "こんにちは。")
                    self.assertEqual(line["integrated_direction"]["rate"], "1.00")
                    self.assertEqual(line["integrated_direction"]["direction"], "笑顔で")

    def test_ordinary_bar_in_the_text_stays(self) -> None:
        line = parse("NORMAL|A|こんにちは|でも" + SUFFIX)[0]
        self.assertEqual(line["text"], "こんにちは|でも")

    def test_padded_and_full_width_separators_keep_every_field(self) -> None:
        from server.modules.direction_fields import parse_direction_values

        self.assertEqual(
            parse_direction_values("emoji=NONE | rate=1.10 | gap=0.50 | direction=笑顔で | cue=NONE"),
            {"emoji": "NONE", "rate": "1.10", "gap": "0.50", "direction": "笑顔で", "cue": "NONE"},
        )
        self.assertEqual(parse_direction_values("emoji＝NONE｜rate＝1.10｜gap=0.50")["gap"], "0.50")
        self.assertEqual(parse_direction_values("direction=静かに | まだ続く | rate=1.0")["direction"], "静かに | まだ続く")

    def test_line_assistant_record_without_the_double_bar(self) -> None:
        from server.modules.llm_response_formatters import parse_generated_lines

        rows = parse_generated_lines("LINE|こんにちは。|emoji=NONE|rate=1.00|gap=0.70|direction=穏やかに|cue=NONE")
        self.assertEqual(rows[0]["text"], "こんにちは。")
        self.assertEqual(rows[0]["direction_values"]["direction"], "穏やかに")


class LeakedMarkupTests(unittest.TestCase):
    def test_tags_job_drops_a_leaked_emoji_anchor_from_the_spoken_text(self) -> None:
        raw = "NORMAL|A|こんにちは。😊@こんにちは" + SUFFIX
        self.assertEqual(parse(raw, "tags")[0]["text"], "こんにちは。")
        self.assertEqual(parse(raw, "emoji")[0]["text"], "こんにちは。")

    def test_bold_label_keeps_no_stray_star(self) -> None:
        from server.modules.llm_response_formatters import parse_instruction

        self.assertEqual(parse_instruction("**依頼文**: 彩が謝る"), "依頼文: 彩が謝る")
        self.assertEqual(parse_instruction("* 彩が謝る"), "彩が謝る")


class PlaceholderFormTests(unittest.TestCase):
    def test_braces_and_angle_brackets_are_removed_like_square_brackets(self) -> None:
        from server.modules.script_assistant_placeholders import hold_placeholders, strip_stray_placeholders

        self.assertEqual(strip_stray_placeholders("{EMOJI_1}こんにちは<MARK_2>｛ｅｍｏｊｉ＿３｝", "こんにちは"), "こんにちは")
        self.assertEqual(strip_stray_placeholders("[EMOJI_1]こんにちは", "こんにちは"), "こんにちは")
        self.assertEqual(strip_stray_placeholders("{EMOJI_1}こんにちは", "{EMOJI_1}こんにちは"), "{EMOJI_1}こんにちは")
        held = hold_placeholders("{EMOJI_1}こんにちは", 1, set(), "emoji")
        self.assertNotIn("{", held)
        self.assertNotIn("}", held)


class SpeakerLabelTests(unittest.TestCase):
    def test_own_alias_label_and_whole_quote_are_removed(self) -> None:
        for body in ("A：こんにちは。", "A: こんにちは。", "「こんにちは。」", "A：「こんにちは。」", "A「こんにちは。」"):
            with self.subTest(body=body):
                self.assertEqual(parse("NORMAL|A|" + body + SUFFIX)[0]["text"], "こんにちは。")

    def test_other_labels_and_partial_quotes_stay(self) -> None:
        for body in ("B：来たよ。", "「はい」と彼女は言った。", "彩「こんにちは。」", "「甲」と「乙」"):
            with self.subTest(body=body):
                self.assertEqual(parse("NORMAL|A|" + body + SUFFIX)[0]["text"], body)

    def test_cast_name_label_is_removed_only_when_it_names_the_line_speaker(self) -> None:
        names = {"c1": ["彩"], "c2": ["葵"]}
        raw = "NORMAL|A|彩「こんにちは。」" + SUFFIX + "\nNORMAL|B|彩：違うよ。" + SUFFIX + "\nNORMAL|B|葵：うん。" + SUFFIX
        lines = parse_dialogue_protocol(
            raw, allowed_speakers=ALLOWED, speaker_aliases=ALIASES, speaker_names=names,
        )["lines"]
        self.assertEqual([line["text"] for line in lines], ["こんにちは。", "彩：違うよ。", "うん。"])

    def test_open_record_text_loses_its_own_label_too(self) -> None:
        lines = parse("::LINE_A\nTEXT|A：こんにちは。\n::END")
        self.assertEqual(lines[0]["text"], "こんにちは。")

    def test_leading_stage_direction_moves_to_an_empty_direction_field_only(self) -> None:
        line = parse("NORMAL|A|（笑いながら）こんにちは。" + SUFFIX)[0]
        self.assertEqual(line["text"], "こんにちは。")
        self.assertEqual(line["integrated_direction"]["direction"], "笑いながら")
        kept = parse("NORMAL|A|（笑いながら）こんにちは。||emoji=NONE|rate=1.00|gap=0.70|direction=穏やかに|cue=NONE")[0]
        self.assertEqual(kept["text"], "（笑いながら）こんにちは。")
        no_field = parse("A|（笑いながら）こんにちは。")[0]
        self.assertEqual(no_field["text"], "（笑いながら）こんにちは。")
        self.assertEqual(parse("NORMAL|A|こんにちは（笑）。" + SUFFIX)[0]["text"], "こんにちは（笑）。")


class EmojiStrippingTests(unittest.TestCase):
    def test_ordinary_symbols_are_not_mistaken_for_emoji(self) -> None:
        from server.modules.draft_validation import strip_draft_emojis

        for text in ("○○さん、★いいね♪", "☆彡 ♥ ▶ ♨ ☎ ✔ ◀ ♀", "→ ← ※ ◎ ●"):
            self.assertEqual(strip_draft_emojis(text), text)

    def test_emoji_symbols_and_tag_sequences_are_removed(self) -> None:
        from server.modules.draft_validation import strip_draft_emojis

        tag_flag = "".join(chr(code) for code in (0x1F3F4, 0xE0067, 0xE0062, 0xE0065, 0xE006E, 0xE0067, 0xE007F))
        self.assertEqual(strip_draft_emojis("旗" + tag_flag + "です。"), "旗です。")
        self.assertEqual(strip_draft_emojis("晴れ\u2600\ufe0fだ\u2764\ufe0f"), "晴れだ")
        self.assertEqual(strip_draft_emojis("番号\u2705\u26a1"), "番号")

    def test_proposed_emoji_filter_removes_a_keycap_sequence_entirely(self) -> None:
        from server.modules.llm_emoji_policy import filter_llm_proposed_emojis

        self.assertEqual(filter_llm_proposed_emojis("1\ufe0f\u20e3番です。", allowed=set()), "番です。")
        self.assertEqual(filter_llm_proposed_emojis("10番と#1と*", allowed=set()), "10番と#1と*")


class ReasoningWrapperTests(unittest.TestCase):
    def test_think_block_lines_never_become_dialogue(self) -> None:
        lines = parse("<think>\nA|ここでは怒らせる\n</think>\nNORMAL|A|こんにちは。" + SUFFIX)
        self.assertEqual([line["text"] for line in lines], ["こんにちは。"])

    def test_one_line_think_block_keeps_the_valid_record_after_it(self) -> None:
        lines = parse("<think>考える</think>NORMAL|A|こんにちは。" + SUFFIX)
        self.assertEqual([line["text"] for line in lines], ["こんにちは。"])

    def test_response_that_starts_inside_the_thought_keeps_only_the_answer(self) -> None:
        self.assertEqual(strip_reasoning_wrappers("考え中\nA|仮\n</think>\nNORMAL|A|本番"), "\nNORMAL|A|本番")

    def test_truncated_thought_is_dropped_and_plain_text_is_untouched(self) -> None:
        self.assertEqual(strip_reasoning_wrappers("<think>途中で切れ"), "")
        self.assertEqual(strip_reasoning_wrappers("a<b とても<br>いい"), "a<b とても<br>いい")
        self.assertEqual(strip_reasoning_wrappers("<think>x</think>彩が謝る"), "彩が謝る")
        self.assertEqual(strip_reasoning_wrappers("こんにちは。<|im_end|>"), "こんにちは。")


class ReadingPathTests(unittest.TestCase):
    def test_formatter_and_non_streaming_reader_drop_the_reasoning_block(self) -> None:
        import io
        import json

        from server.modules.llm_response_formatters import parse_instruction
        from server.modules.llm_response_reading import _non_stream_response_content

        self.assertEqual(parse_instruction("<think>x</think>彩が謝る"), "彩が謝る")
        body = {"choices": [{"message": {"content": "<think>考える</think>NORMAL|A|こんにちは。"}, "finish_reason": "stop"}]}
        response = io.BytesIO(json.dumps(body).encode())
        content, _total = _non_stream_response_content(response, None, None, None)
        self.assertEqual(content, "NORMAL|A|こんにちは。")


class InvisibleCharacterTests(unittest.TestCase):
    def test_zero_width_bidi_and_control_characters_are_removed(self) -> None:
        raw = "NORMAL|A|こ\u200bんに\u2060ちは\u200e\u0007。" + SUFFIX
        self.assertEqual(parse(raw)[0]["text"], "こんにちは。")
        self.assertEqual(strip_invisible_characters("a\tb\nc\u202ed"), "a\tb\ncd")

    def test_emoji_joiner_stays(self) -> None:
        self.assertEqual(strip_invisible_characters("\U0001f468\u200d\U0001f469"), "\U0001f468\u200d\U0001f469")


if __name__ == "__main__":
    unittest.main()
