"""Repeats across the last chapter (owner decision C, 2026-12-12) and the job's stop reason, replayed from a record.

Built-in oMLX Gemma 4 26B-A4B record ai_job_4acfb21d3f7c (60 minutes, context 32,768, record files 2026-12-12 09:26 to
09:42 JST; no LLM call). The last chapter holds D8.1 to D8.5. Decision A counted only the ending D8.5, so the closing
lines 「ええ。一歩ずつ、大切に。」「さあ、行きましょう！」 were stored six times each across D8.3, D8.4 and D8.5. The lists below
are the lines each call had after the duplicate filter: forward-pipeline.json's acceptedDialogue split by the calls'
acceptedLines, and dialogue-61 as in tests/test_draft_ending_repeats.py's earlier replay (13 lines, 9 stored). The job
ended `draft_no_usable_output,incomplete_developments`: the reason of the copy-only call 57 (D8.3) was still set when
the ending settled in call 61.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from collections import Counter
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import draft_scene_settlement as settlement
from server.registry import deps
from test_draft_ending_repeats import _accept, _ending_run, _ending_texts, _job_run

D8_1 = [
    "夜の帳がゆっくりと、新しい朝へと溶けていくわね。",
    "ええ。窓から差し込む光が、まるで新しい世界の幕開けを祝っているようです。",
    "私たちの物語も、こうして新しい一歩を踏み出す準備が整ったみたい。",
    "ふふ。悠希さんが示してくださった道があれば、迷うことはございません。",
    "そう言ってもらえると心強いわ。これからは、二人で刻んでいく時間なのよ。",
    "はい。この光の中で、あなたの隣を歩める幸せを……大切にいたします。",
    "さあ、行きましょう。新しい一日が、私たちを待っているわ。",
]
D8_2 = [
    "はい。悠希さんの隣を歩める幸せを……大切にいたします。",
    "ふふ。そう言ってもらえると、なんだか照れてしまうわね。",
    "でも、本当に……。これからは、あなたと歩む時間が、当たり前の日常になっていくのね。",
    "ええ。夜が明け、光が降り注ぐこの瞬間こそが、私たちの新しい始まりなのです。",
    "ふふ。まるで、世界が祝福してくれているみたい。",
    "さあ、準備はいい？新しい景色を、一緒に見に行きましょう。",
    "はい、悠希さん。どこまでも、あなたの歩む道へ。",
    "ふふ、そんなに凛とした顔をしないで。少しだけ、甘えてもいいのよ？",
    "ふふ……。はい。今は、この温もりを大切に、一歩ずつ進んでまいります。",
    "ええ。私たちの物語は、ここから、もっと豊かに紡がれていくのだから。",
    "さあ……。新しい一日へ、出発しましょう！",
    "はい。共に、歩み続けましょう。",
]
D8_3 = [
    "ふふ。準備は整ったわね。新しい一歩を、踏み出す時よ。",
    "はい。悠希さんの歩む道に、光が満ちていきますように。",
    "ありがとう。……さあ、行きましょう。",
    "ええ。一歩ずつ、大切に。",
    "ふふ。あなたの隣を歩けることが、こんなにも心強いなんて。",
    "私もです。悠希さんの傍で、新しい景色を見るのが楽しみです。",
    "私たちの物語は、まだ始まったばかり。これからが本番よ。",
    "ええ。最高のパートナーと共に、輝く未来へと。",
    "ふふ。それでは、新しい一日へ。",
    "さあ、行きましょう！",
]
STEP, GO = "ええ。一歩ずつ、大切に。", "さあ、行きましょう！"
SOFT, ERA = "ふふ。それでは、一歩ずつ……。", "ええ。新しい時代へと、共に。"
D8_4_59 = [STEP, GO, "新しい朝の光が、私たちを祝福してくれているようです。",
           "ええ。この光が、私たちの歩む道を照らし続けてくれるわ。",
           "悠希さんがいてくださる限り、私は迷うことはありません。",
           "私もよ。あなたと共に歩むことが、私の新しい使命だわ。", SOFT, ERA,
           "はい。新しい物語のページを、めくりましょう。"]
D8_4_60 = [STEP, GO, STEP, GO, SOFT, ERA]
ROWS_61 = [
    ("B", "さあ、行きましょう。新しい一日が、私たちを待っているわ。"),
    ("A", "はい。一歩ずつ、大切に。"),
    ("B", "ふふ。準備は整ったわね。新しい一歩を、踏み出す時よ。"),
    ("A", "はい。悠希さんの歩む道に、光が満ちていきますように。"),
    ("B", "ありがとう。……さあ、行きましょう。"),
    ("A", "ええ。一歩ずつ、大切に。"),
    ("B", "ふふ。あなたの隣を歩けることが、こんなにも心強いなんて。"),
    ("A", "私もです。悠希さんの傍で、新しい景色を見るのが楽しみです。"),
    ("B", "私たちの物語は、まだ始まったばかり。これからが本番よ。"),
    ("A", "ふふ。それでは、新しい一日へ。"),
    ("B", "さあ、行きましょう！"),
    ("A", "ええ。一歩ずつ、大切に。"),
    ("B", "さあ、行きましょう！"),
    ("A", "新しい朝の光が、私たちを祝福してくれているようです。"),
    ("B", "ええ。この光が、私たちの歩む道を照らし続けてくれるわ。"),
    ("A", "悠希さんがいてくださる限り、私は迷うことはありません。"),
    ("B", "私もよ。あなたと共に歩むことが、私の新しい使命だわ。"),
    ("A", "ふふ。それでは、一歩ずつ……。"),
    ("B", "ええ。新しい時代へと、共に。"),
    ("A", "はい。新しい物語のページを、めくりましょう。"),
    ("A", "ええ。一歩ずつ、大切に。"),
    ("B", "さあ、行きましょう！"),
    ("A", "ええ。一歩ずつ、大切に。"),
    ("B", "さあ、行きましょう！"),
    ("A", "ふふ。それでは、一歩ずつ……。"),
    ("B", "ええ。新しい時代へと、共に。"),
]
# dialogue-61 after the duplicate filter (13 of its 26 lines); every closing line is under its 12 characters. Decision A
# stored 9 of them.
RECORDED_61 = ["はい。一歩ずつ、大切に。", STEP, GO, STEP, GO, SOFT, ERA, STEP, GO, STEP, GO, SOFT, ERA]
CALLS = [(54, "D8.1", D8_1), (56, "D8.2", D8_2), (58, "D8.3", D8_3), (59, "D8.4", D8_4_59), (60, "D8.4", D8_4_60),
         (61, "D8.5", RECORDED_61)]
LAST_CHAPTER = ["D8.1", "D8.2", "D8.3", "D8.4", "D8.5"]


def _chapter_run():
    run = _ending_run(LAST_CHAPTER)
    run.developments = [["D7.6|x"], [f"{source}|x" for source in LAST_CHAPTER]]
    return run


def _chapter_texts(run) -> list[str]:
    return [line["text"] for line in run.drafted[0]["dialogue"]["lines"] if line["development_id"] in LAST_CHAPTER]


class LastChapterRepeatTests(unittest.TestCase):
    def test_run_48_keeps_every_line_of_the_last_chapter_at_most_twice(self) -> None:
        run = _chapter_run()
        dropped, settled = {}, {}
        for call, source, texts in CALLS:
            candidate, dropped[call] = _accept(run, call, texts, source=source)
            settled[call] = settlement.settle_by_repeat(run, candidate, {"_finish_reason": "stop"}, "")
        self.assertEqual(dropped, {54: 0, 56: 0, 58: 0, 59: 0, 60: 4, 61: 12})  # decision A alone: 61 dropped 4
        self.assertEqual(settled, {54: False, 56: False, 58: False, 59: False, 60: False, 61: True})
        self.assertEqual(run.ending_settled_by_repeat, {"call": 61, "dropped": 12})  # as recorded, settled in 61
        self.assertEqual([drop["source"] for drop in run.ending_repeat_drops], ["D8.4"] * 4 + ["D8.5"] * 12)
        texts = _chapter_texts(run)
        recorded = sum(len(texts) for _call, _source, texts in CALLS[:5]) + 9
        self.assertEqual((recorded, len(texts), sum(len(text) for text in texts)), (53, 41, 995))  # recorded 1,141
        self.assertLessEqual(max(Counter(texts).values()), 2)
        self.assertEqual([texts.count(text) for text in (STEP, GO, SOFT, ERA)], [2, 2, 2, 2])  # recorded 6, 6, 4, 4
        self.assertEqual(_ending_texts(run), ["はい。一歩ずつ、大切に。"])  # a variant, so not the same line as STEP

    def test_a_drop_in_an_earlier_scene_of_the_last_chapter_finishes_nothing(self) -> None:
        run = _chapter_run()
        _accept(run, 1, [GO, GO], source="D8.3")
        candidate, dropped = _accept(run, 2, [GO, "新しい朝の光が、私たちを祝福してくれているようです。"], source="D8.4")
        self.assertEqual((dropped, run.ending_repeats_now), (1, 0))
        self.assertFalse(settlement.settle_by_repeat(run, candidate, {"_finish_reason": "stop"}, ""))
        self.assertNotIn("ending_settled_by_repeat", run.__dict__)

    def test_a_single_chapter_plan_keeps_decision_a_only(self) -> None:
        for developments in ([["D1.1|x", "D1.2|x", "D1.3|x"]], [[], ["D1.1|x", "D1.2|x", "D1.3|x"]]):
            run = _ending_run(["D1.1", "D1.2", "D1.3"])
            run.developments = developments
            self.assertEqual(_accept(run, 1, [GO, GO, GO], source="D1.2")[1], 0)  # a middle scene keeps every line
            self.assertEqual(_accept(run, 2, [GO, GO, GO], source="D1.3")[1], 1)  # the ending's own third copy

    def test_a_run_without_the_plans_chapters_keeps_decision_a_only(self) -> None:
        run = _ending_run(LAST_CHAPTER)
        del run.developments
        self.assertEqual(_accept(run, 1, [GO, GO, GO], source="D8.4")[1], 0)
        self.assertEqual(_accept(run, 2, [GO, GO, GO])[1], 1)

    def test_an_empty_chapter_before_the_last_one_changes_nothing(self) -> None:
        run = _chapter_run()
        run.developments = [["D7.6|x"], [], [f"{source}|x" for source in LAST_CHAPTER]]
        self.assertEqual(_accept(run, 1, [GO, GO, GO], source="D8.3")[1], 1)

    def test_short_backchannels_before_the_ending_are_neither_counted_nor_dropped(self) -> None:
        run = _chapter_run()
        short = ["はい。", "ええ。", "……。", "ふふ。", "はい……。"]
        _, dropped = _accept(run, 1, short * 3, source="D8.3")
        self.assertEqual(dropped, 0)
        self.assertEqual(_accept(run, 2, ["はい。", "はい。", "はい。", "ありがとう。"] * 3, source="D8.4")[1], 1)
        # In the ending decision A is unchanged: its own short lines count, the earlier scenes' do not.
        candidate, dropped = _accept(run, 3, ["はい。", "……。", "はい。", "はい。"])
        self.assertEqual((dropped, [line["text"] for line in candidate["lines"]]), (1, ["はい。", "……。", "はい。"]))

    def test_a_last_chapter_of_only_the_ending_counts_the_ending_alone(self) -> None:
        run = _ending_run(["D7.6", "D8.1"])
        run.developments = [["D7.6|x"], ["D8.1|x"]]
        self.assertEqual(_accept(run, 1, [GO, GO], source="D7.6")[1], 0)
        self.assertEqual(_accept(run, 2, [GO, GO, GO], source="D8.1")[1], 1)
        self.assertEqual(_ending_texts(run), [GO, GO])


class StopReasonTests(unittest.TestCase):
    """The job's stop reason is the last call's: the copy-only call 57 no longer labels run 48."""

    def setUp(self) -> None:
        deps.DRAFT_JOBS["job-ending-b"] = {"usedDialogueBatchSizes": [], "dialogueBatchHistory": [],
                                           "dialogueBatchShrinkReasons": [], "developmentAcceptance": {}}
        self.addCleanup(deps.DRAFT_JOBS.pop, "job-ending-b", None)
        for name in ("draft_job_state.update_draft_job", "draft_job_state.advance_draft_progress",
                     "workspace.record_draft_yield"):
            patcher = patch(f"server.modules.{name}")
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _call(run, source: str, rows: list[tuple[str, str]]) -> bool:
        lines = [{"character_id": speaker, "text": text, "development_id": source} for speaker, text in rows]
        run.select = lambda: ([f"{source}|x"], [source], 900, {source: 900})
        run.generate = lambda *_args: ({"lines": lines, "_finish_reason": "stop"}, "")
        return run.step()

    def test_the_settled_ending_after_a_copy_only_call_reports_only_the_unfinished_scene(self) -> None:
        run = _job_run()
        run.developments = run.pending = [["D7.6|x"], [f"{source}|x" for source in LAST_CHAPTER]]
        run.planned_targets = {source: 600 for source in LAST_CHAPTER}
        run.source_chapters = {source: 0 for source in LAST_CHAPTER}  # one drafted chapter holds the stored lines
        run.completed, run.calls, run.prior_texts = ["D8.1", "D8.2"], 56, D8_1 + D8_2
        _accept(run, 54, D8_1, source="D8.1")
        _accept(run, 56, D8_2, source="D8.2")
        self.assertTrue(self._call(run, "D8.3", list(zip("BAB", D8_2[5:8]))))  # dialogue-57's first lines, copies
        self.assertEqual((run.stop_reason, run.recovery_queue), ("draft_no_usable_output", ["D8.3"]))
        _accept(run, 58, D8_3, source="D8.3")  # D8.3 then finished; D8.4 used both attempts unfinished
        _accept(run, 59, D8_4_59, source="D8.4")
        _accept(run, 60, D8_4_60, source="D8.4")
        run.completed.append("D8.3")
        run.finalized_incomplete, run.recovery_queue, run.calls = {"D8.4"}, [], 60
        run.prior_texts += D8_3 + D8_4_59 + D8_4_60
        self.assertFalse(self._call(run, "D8.5", ROWS_61))  # dialogue-61
        # Recorded: 9 accepted, 17 discarded (13 duplicates and decision A's 4); decision C drops 8 more.
        self.assertEqual((run.evidence[-1]["acceptedLines"], run.evidence[-1]["discardedLines"]), (1, 25))
        self.assertIn("D8.5", run.completed)
        self.assertEqual(run.ending_settled_by_repeat, {"call": 61, "dropped": 12})
        # Recorded: draft_no_usable_output,incomplete_developments. The unfinished D8.4 still shows.
        self.assertEqual(run.completion_reasons(), "incomplete_developments")

    def test_a_copy_only_last_call_keeps_its_reason(self) -> None:
        run = _job_run()
        run.prior_texts = list(D8_2)
        self.assertTrue(self._call(run, "D8.5", list(zip("BAB", D8_2[5:8]))))
        self.assertEqual(run.stop_reason, "draft_no_usable_output")
        run.ending_pending = False
        run.finalized_incomplete = {"D8.5"}
        self.assertEqual(run.completion_reasons(), "draft_no_usable_output,incomplete_developments")


if __name__ == "__main__":
    unittest.main()
