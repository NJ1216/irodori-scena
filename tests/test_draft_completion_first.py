"""Local jobs finish their scenes before they keep the length (docs/notes/ai-draft-pipeline.md, completion first)."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest
from types import SimpleNamespace

import server.app  # noqa: F401
from server.modules.draft_dialogue_job import DraftDialogueRun

PLANNED = {"D1.1": 300, "D1.2": 300, "D2.1": 600, "D2.2": 400}  # D2.1 is the climax


def _run(provider: str, model: str = "m") -> DraftDialogueRun:
    run = object.__new__(DraftDialogueRun)
    run.request = SimpleNamespace(provider=provider, model=model, target_minutes=5, speech_rate=1.0, line_gap=.7,
                                  expression_control="tags")
    run.planned_targets, run.ending_source, run.ending_pending = dict(PLANNED), "D2.2", True
    run.coverage_queue, run.recovery_queue, run.batch_size, run.max_block = ["D1.2", "D2.1"], [], 1, 900
    run.source_characters, run.attempt_counts, run.completed = {}, {}, []
    run.finalized_incomplete, run.planned_shares, run.inferred_complete, run.reopened = set(), {}, {}, set()
    run.developments = [[f"{source}|展開" for source in PLANNED]]
    run.drafted, run.accepted, run.target, run.calls, run.call_limit = [], 0, 1600, 1, 9
    return run


def _write(run: DraftDialogueRun, source: str, characters: int, finish: str = "stop") -> None:
    """One call's outcome: new lines of the scene, which the model reports as unfinished."""
    run.attempt_counts[source] = run.attempt_counts.get(source, 0) + 1
    lines = [{"development_id": source, "text": "あ" * characters}]
    completed = run._settle([source], set(), {"lines": lines, "_finish_reason": finish}, {"lines": lines},
                            {source: PLANNED[source]}, 0)
    run.finalized_incomplete.update({source} - completed if run.attempt_counts[source] >= 2 else set())
    run.completed.extend(completed)
    run.source_characters[source] = run.source_characters.get(source, 0) + characters
    run.accepted += characters
    run.drafted = [{"dialogue": {"lines": [{"text": "あ" * run.accepted}]}}]
    run._resolve_attempt([source], completed, useful=True, requested={source: PLANNED[source]})


class CompletionFirstTests(unittest.TestCase):
    def test_an_open_scene_is_continued_once_whatever_its_length(self) -> None:
        for provider in ("scena-local", "ollama"):
            for finish in ("stop", "length"):
                with self.subTest(provider=provider, finish=finish):
                    run = _run(provider)
                    _write(run, "D1.1", 1500, finish)  # five times its share, past the target without the ending
                    self.assertEqual(run.select()[1], ["D1.1"])
                    _write(run, "D1.1", 80, "stop")
                    self.assertEqual(run.completed, ["D1.1"])
                    self.assertEqual(run.select()[1], ["D1.2"])

    def test_an_overrun_does_not_shrink_the_climax_or_the_ending(self) -> None:
        for provider in ("scena-local", "ollama"):
            with self.subTest(provider=provider):
                run = _run(provider)
                _write(run, "D1.1", 1500)
                self.assertEqual(run.source_shares(["D2.1", "D2.2"]), {"D2.1": 600, "D2.2": 400})

    def test_other_providers_keep_the_length_rules(self) -> None:
        for provider, model in (("openai", "m"), ("lmstudio", "m"), ("ollama", "gpt-oss:120b-cloud")):
            with self.subTest(provider=provider, model=model):
                run = _run(provider, model)
                _write(run, "D1.1", 1500)
                self.assertEqual((run.completed, run.recovery_queue), (["D1.1"], []))
                self.assertLess(run.source_shares(["D2.1"])["D2.1"], 600)

    def test_the_endings_calls_stay_reserved(self) -> None:
        run = _run("ollama")
        run.ending_limit, run.call_limit = 2, 3
        _write(run, "D1.1", 1500)
        self.assertEqual(run.select()[1], ["D1.2"])


if __name__ == "__main__":
    unittest.main()
