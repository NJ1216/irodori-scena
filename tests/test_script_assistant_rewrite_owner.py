"""A paraphrase record that names its row but not its speaker keeps its owner (recorded on gemma4:12b-mlx)."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from server.app import app as _app  # noqa: F401
from server.modules.runtime_state import DRAFT_LLM_THREAD_CONTEXT, SCRIPT_ASSISTANT_JOBS
from server.modules.script_assistant_jobs import run_script_assistant_job
from test_script_assistant_v5 import V5Case, line, project, request, rows_of, run

# Ollama gemma4:12b-mlx, DEV 2026-12-11: the speaker field is missing, the body keeps an inline tag and the tag
# anchors partly miss the new text. The job failed with "LLMから利用できる発話行を取得できませんでした".
RECORDED = (
    "R1|……[surprised]本当ですか。……ゆうき、さん。||tags=surprised@ええ;sharp gasp@本当ですか||base=calm"
    "||rate=0.90||gap=0.70||direction=驚きを隠せない様子で、静かに声を震わせる||cue=NONE"
)


class RewriteOwnerTests(V5Case):
    def test_the_recorded_line_is_kept_its_inline_tag_removed_and_its_matching_anchor_applied(self) -> None:
        job, _ = run(request("paraphrase"), RECORDED, line("target", "a", "……[surprised]ええ。……悠希、さん。"))
        self.assertEqual(job["status"], "completed")
        row = rows_of(job)[0]
        self.assertEqual((row["characterId"], row["originalLineId"]), ("a", "target"))
        self.assertEqual(row["text"], "……[sharp gasp]本当ですか。……ゆうき、さん。")
        self.assertEqual(row["baseDelivery"], ["calm"])

    def test_each_record_keeps_its_own_row_whether_or_not_it_names_the_speaker(self) -> None:
        answer = "R2|蓮|二つ目です。||tags=NONE\nR1|一つ目です。||tags=NONE\nR3|行き先のない行||tags=NONE"
        job, _ = run(request("paraphrase", line_ids=["one", "two"]), answer, line("one", "a", "最初の行"), line("two", "b", "次の行"))
        rows = rows_of(job)
        self.assertEqual([(row["originalLineId"], row["characterId"], row["text"]) for row in rows],
                         [("one", "a", "一つ目です。"), ("two", "b", "二つ目です。")])

    def test_another_casts_name_in_the_speaker_field_is_dropped_and_the_row_keeps_its_speaker(self) -> None:
        job, _ = run(request("paraphrase"), "R1|蓮|言い換えです。||tags=NONE", line("target", "a", "元の行"))
        row = rows_of(job)[0]
        self.assertEqual((row["characterId"], row["text"]), ("a", "言い換えです。"))

    def test_a_body_that_still_holds_the_separator_is_never_stored(self) -> None:
        for answer in ("R1|A|蓮|言い換えです。||tags=NONE", "R1|誰か|言い換えです。||tags=NONE"):
            with self.subTest(answer=answer):
                job, _ = run(request("paraphrase"), answer, line("target", "a", "元の行"))
                self.assertEqual(job["status"], "failed")
                self.assertNotIn("groups", job)

    def test_a_record_with_its_alias_is_read_as_before(self) -> None:
        job, _ = run(request("paraphrase"), "R1|A|言い換えです。||tags=NONE", line("target", "a", "元の行"))
        self.assertEqual(rows_of(job)[0]["text"], "言い換えです。")



def run_replies(replies: list[str], *lines: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Run a paraphrase whose successive dialogue calls answer with `replies` (then nothing); the proposal rows."""
    job_id = "script_assistant_job_retry"
    SCRIPT_ASSISTANT_JOBS[job_id] = {"id": job_id, "status": "planning", "cancelRequested": False, "expressionControl": "tags"}
    answers = iter(replies)

    def fake(*_args: Any, **_kw: Any) -> str:
        DRAFT_LLM_THREAD_CONTEXT.finish_reason = "stop"
        return next(answers, "")

    req = request("paraphrase", line_ids=[str(item["id"]) for item in lines])
    with (
        patch("server.modules.workspace.draft_debug_directory", return_value=Path("/tmp/script-assistant-retry-test")),
        patch("server.modules.script_assistant_jobs._call", side_effect=fake),
        patch("server.modules.script_assistant_fitting.context_limit", return_value=32768),
    ):
        run_script_assistant_job(job_id, req, project(*lines))
    job = SCRIPT_ASSISTANT_JOBS[job_id]
    return [(row["originalLineId"], row["characterId"], row["text"]) for row in rows_of(job)] if job.get("groups") else []


class RetryOwnershipTests(V5Case):
    LINES = (line("one", "a", "最初の行"), line("two", "b", "次の行"), line("three", "a", "最後の行"))

    def test_a_later_line_accepted_first_keeps_its_own_row(self) -> None:
        rows = run_replies(["R2|B|二つ目です。||tags=NONE", "R1|A|一つ目です。||tags=NONE"], *self.LINES[:2])
        self.assertEqual(rows, [("one", "a", "一つ目です。"), ("two", "b", "二つ目です。")])

    def test_a_retry_in_reverse_order_is_put_back_in_source_order(self) -> None:
        replies = ["R3|A|三つ目です。||tags=NONE", "R2|B|二つ目です。||tags=NONE\nR1|A|一つ目です。||tags=NONE"]
        self.assertEqual(run_replies(replies, *self.LINES),
                         [("one", "a", "一つ目です。"), ("two", "b", "二つ目です。"), ("three", "a", "三つ目です。")])

    def test_a_retry_that_returns_nothing_leaves_the_missing_line_alone(self) -> None:
        self.assertEqual(run_replies(["R2|B|二つ目です。||tags=NONE"], *self.LINES[:2]), [("two", "b", "二つ目です。")])

    def test_a_retry_that_repeats_the_same_reply_never_moves_a_row(self) -> None:
        reply = "R1|A|壊|れた||tags=NONE\nR2|B|二つ目です。||tags=NONE"
        self.assertEqual(run_replies([reply, reply], *self.LINES[:2]), [("two", "b", "二つ目です。")])


# Claude Sonnet 5.5, DEV 2026-12-11: paraphrase rows without their rewrite id (script_assistant_job_02c7fdf79fb4,
# script_assistant_job_66a1799b276a; each job asked for one line). Several such rows are only owned by their order.
CLAUDE_ROWS = (
    "A|ねえ、聞いてください||tags=hesitant@line_start|base=gentle|rate=0.95|gap=0.70"
    "|direction=ためらいながらも、思い切って穏やかに呼びかける|cue=NONE",
    "A|ええ…夜風の音に耳を澄ませていると、ほんの少しだけ。||tags=wistful@line_start;soft breathy sigh@ええ…"
    "|base=wistful|rate=0.92|gap=0.60|direction=静かに翳りを滲ませて|cue=NONE",
)


class UnnumberedOwnershipTests(V5Case):
    LINES = (line("one", "a", "最初の行"), line("two", "a", "次の行"), line("three", "b", "最後の行"))

    def test_the_recorded_lone_row_keeps_its_row(self) -> None:
        self.assertEqual(run_replies([CLAUDE_ROWS[0]], self.LINES[0]), [("one", "a", "[hesitant]ねえ、聞いてください")])

    def test_rows_without_ids_are_owned_in_order_when_count_and_speakers_match(self) -> None:
        self.assertEqual(run_replies(["\n".join(CLAUDE_ROWS)], *self.LINES[:2]), [
            ("one", "a", "[hesitant]ねえ、聞いてください"), ("two", "a", "[soft breathy sigh]ええ…夜風の音に耳を澄ませていると、ほんの少しだけ。"),
        ])

    def test_a_count_mismatch_leaves_every_row_unowned(self) -> None:
        self.assertEqual(run_replies(["\n".join(CLAUDE_ROWS)], *self.LINES), [])

    def test_a_speaker_mismatch_leaves_every_row_unowned(self) -> None:
        self.assertEqual(run_replies(["\n".join(CLAUDE_ROWS)], self.LINES[0], self.LINES[2]), [])

    def test_a_reply_mixing_ids_and_no_ids_owns_only_the_numbered_rows(self) -> None:
        reply = "R2|A|二つ目です。||tags=NONE\nA|一つ目です。||tags=NONE"
        self.assertEqual(run_replies([reply], *self.LINES[:2]), [("two", "a", "二つ目です。")])

    def test_a_retry_for_the_missing_row_owns_its_unnumbered_answer(self) -> None:
        replies = ["R1|A|一つ目です。||tags=NONE", "A|二つ目です。||tags=NONE"]
        self.assertEqual(run_replies(replies, *self.LINES[:2]), [("one", "a", "一つ目です。"), ("two", "a", "二つ目です。")])


if __name__ == "__main__":
    unittest.main()
