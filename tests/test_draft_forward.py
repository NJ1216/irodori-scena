import scena_test_isolation  # noqa: F401
import unittest

from server.modules.draft_stream_progress import draft_stream_progress_reporter, estimate_streamed_text_characters

from server.app import (
    DRAFT_JOBS,
    DRAFT_JOBS_LOCK,
    draft_generation_target,
    minimum_acceptable_characters,
    required_draft_developments,
)
from server.draft_protocol import parse_dialogue_protocol


class DraftForwardPolicyTests(unittest.TestCase):
    def test_structured_progress_counts_complete_and_open_text_strings_only(self) -> None:
        content = '{"lines":[{"speaker":"A","text":"完成\\u3057た"},{"text":"途中です'
        self.assertEqual(estimate_streamed_text_characters(content), 8)

    def test_structured_progress_ignores_other_string_fields(self) -> None:
        content = '{"title":"数えない","text":"台詞","direction":"これも数えない"}'
        self.assertEqual(estimate_streamed_text_characters(content), 2)

    def test_streamed_partial_text_updates_estimate_without_advancing_confirmed_progress(self) -> None:
        job_id = "draft_stream_progress_test"
        with DRAFT_JOBS_LOCK:
            DRAFT_JOBS[job_id] = {
                "id": job_id,
                "status": "generating",
                "phase": "dialogue",
                "overallProgress": 20.0,
                "generatedCharacters": 0,
            }
        try:
            draft_stream_progress_reporter(job_id, 0, {"cast-a": "A"}, 1_000)(
                '{"lines":[{"speaker":"A","text":"' + "あ" * 100
            )
            with DRAFT_JOBS_LOCK:
                job = DRAFT_JOBS[job_id]
                self.assertGreater(job["estimatedGeneratedCharacters"], 0)
                self.assertEqual(job["generatedCharacters"], 0)
                self.assertEqual(job["overallProgress"], 20.0)
                self.assertEqual(job["message"], "応答を確認中")
        finally:
            with DRAFT_JOBS_LOCK:
                DRAFT_JOBS.pop(job_id, None)

    def test_generation_target_adds_ten_percent_and_rounds_up(self) -> None:
        self.assertEqual(draft_generation_target(1800), 1980)
        self.assertEqual(draft_generation_target(1), 2)

    def test_technical_developments_are_separate_from_six_story_chapters(self) -> None:
        self.assertEqual(required_draft_developments(12_960, 2_074, 6), 25)

    def test_twelve_thousand_character_acceptance_boundary(self) -> None:
        self.assertEqual(minimum_acceptable_characters(12_000), 11_500)
        self.assertGreaterEqual(11_500, minimum_acceptable_characters(12_000))
        self.assertLess(11_499, minimum_acceptable_characters(12_000))

    def test_integrated_protocol_keeps_valid_siblings_and_development_ids(self) -> None:
        parsed = parse_dialogue_protocol(
            "B1.1|A|有効な台詞です。||rate=1.0|gap=0.7|direction=静かに|cue=NONE\n"
            "BROKEN\n"
            "B1.2|A|次の有効な台詞です。||rate=oops|gap=0.8|direction=NONE|cue=NONE",
            allowed_speakers={"A"},
        )
        self.assertEqual([line["development_id"] for line in parsed["lines"]], ["B1.1", "B1.2"])
        self.assertEqual([line["text"] for line in parsed["lines"]], ["有効な台詞です。", "次の有効な台詞です。"])

    def test_parser_salvages_redundant_chapter_and_development_scope(self) -> None:
        parsed = parse_dialogue_protocol(
            "C2|D2.3|A|章番号を余分に付けた有効な台詞。||rate=1.0|direction=自然に",
            allowed_speakers={"A"},
        )
        self.assertEqual(len(parsed["lines"]), 1)
        self.assertEqual(parsed["lines"][0]["character_id"], "A")
        self.assertEqual(parsed["lines"][0]["development_id"], "D2.3")
        self.assertEqual(parsed["lines"][0]["source_chapter_id"], "C2")
