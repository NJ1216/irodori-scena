from __future__ import annotations

import scena_test_isolation  # noqa: F401
import server.app  # noqa: F401  (registers the backend dependencies these modules read)
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from audio_fixtures import write_silence
from server.modules.annotation_filter import FREE_TAG_MARKUP, SCOPE_MARKUP, text_for_model
from server.modules.script_routes import create_line_take


class AnnotationFilterTests(unittest.TestCase):
    def test_tags_removed_for_emoji_models(self) -> None:
        self.assertEqual(text_for_model("[soft breathy giggle]こんにちは", "emoji"), "こんにちは")
        self.assertEqual(text_for_model("<whisper>だめ</whisper>だよ", "emoji"), "だめだよ")
        self.assertEqual(text_for_model("<whisper><forceful>あ</forceful></whisper>", "emoji"), "あ")

    def test_compiled_patterns_are_pinned(self) -> None:
        self.assertEqual(FREE_TAG_MARKUP.pattern, r"\[[a-z][a-z0-9 ,'\-]{1,79}\]")
        self.assertEqual(SCOPE_MARKUP.pattern, "</?(?:whisper|soft|slow|fast|forceful|emphasis|stress)>")

    def test_non_tag_brackets_untouched(self) -> None:
        for text in ("[A]参照", "[注]参照", "「[ほんと]」", "<b>太字</b>", "[Soft]"):
            with self.subTest(text=text):
                self.assertEqual(text_for_model(text, "emoji"), text)

    def test_emoji_removed_for_tag_models(self) -> None:
        self.assertEqual(text_for_model("😆こんにちは", "tags"), "こんにちは")
        self.assertEqual(text_for_model("[shy]あ", "tags"), "[shy]あ")

    def test_odd_markup_is_safe(self) -> None:
        self.assertEqual(text_for_model("<whisper>abc", "emoji"), "abc")
        self.assertEqual(text_for_model("[soft", "emoji"), "[soft")
        self.assertEqual(text_for_model("</whisper>x", "emoji"), "x")
        self.assertEqual(text_for_model("", "emoji"), "")
        self.assertEqual(text_for_model("[soft]<whisper></whisper>", "emoji"), "")

    def test_text_for_model_is_idempotent(self) -> None:
        for control in ("emoji", "tags"):
            for text in ("[soft]<whisper>あ😆</whisper>[A]", "", "[注]"):
                once = text_for_model(text, control)
                self.assertEqual(text_for_model(once, control), once)

    def test_line_generation_sends_filtered_text(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            reference = root / "reference.wav"
            write_silence(reference)
            raw = "[soft]<whisper>台詞</whisper>"
            line = {"id": "line", "characterId": "cast", "text": raw}
            project = {
                "settings": {"seed": 7, "steps": 16},
                "characters": [{"id": "cast", "referenceFile": str(reference)}],
                "scenes": [{"lines": [line]}],
            }
            captured: dict = {}

            def synthesize(**kwargs):
                captured["text"] = kwargs["text"]
                write_silence(kwargs["output"])

            with patch("server.modules.constants.MEDIA_ROOT", root / "media"), patch("server.modules.inference.run_irodori", side_effect=synthesize):
                create_line_take(project, line, "quality", take_id="take")

            self.assertEqual(captured["text"], "台詞")
            self.assertEqual(line["text"], raw)

    def test_a_comma_variant_tag_is_one_tag_to_strip_or_keep(self) -> None:
        raw = "[calm, measured narration]こんにちは"
        self.assertEqual(text_for_model(raw, "tags"), raw)
        self.assertEqual(text_for_model(raw, "emoji"), "こんにちは")


if __name__ == "__main__":
    unittest.main()
