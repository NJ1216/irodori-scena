"""Local context sizing from recorded runtime numbers (2026-12-11): token estimate, machine ceilings, job need.

No real LLM calls: tests/fixtures/llm-token-ratio-recorded.json holds every recorded call's prompt characters (system +
compact user JSON), the prompt tokens the runtime reported and the output reservation.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import llm_token_ratio
from server.modules.llm_token_ratio import record_token_sample, tokens_per_character
from server.modules.local_context_capacity import (
    GIB, KvLayout, draft_job_need, kv_layout_from_gguf, memory_context_ceiling, smallest_context_for,
)
from server.modules.omlx_hot_cache_sizing import kv_token_layout

RECORDED = json.loads((Path(__file__).parent / "fixtures" / "llm-token-ratio-recorded.json").read_text(encoding="utf-8"))
COLUMNS = RECORDED["columns"]
CALLS = [dict(zip(COLUMNS, row)) for row in RECORDED["calls"]]
PROVIDER = {"ollama": "ollama", "llama.cpp": "scena-local", "omlx": "scena-local", "anthropic": "openai"}
TARGETS = {1.0: 374, 3.0: 1123, 5.0: 1520, 30.0: 9120}  # recorded forward-pipeline targets


def old_estimate(characters: int) -> int:
    return max(256, math.ceil(characters * 1.15) + 128)


def gemma4(layers: int, kv_heads: int, global_kv_heads: int | None, window: int, shared: int = 0) -> dict:
    """The KV fields of the local Gemma 4 config.json files (five sliding layers, then one full layer)."""
    return {"text_config": {
        "num_hidden_layers": layers, "num_key_value_heads": kv_heads, "num_global_key_value_heads": global_kv_heads,
        "head_dim": 256, "global_head_dim": 512, "sliding_window": window, "num_kv_shared_layers": shared,
        "dtype": "bfloat16", "layer_types": ["full_attention" if index % 6 == 5 else "sliding_attention"
                                             for index in range(layers)]}}


GEMMA4_26B, GEMMA4_31B, GEMMA4_E4B = gemma4(30, 8, 2, 1024), gemma4(60, 16, 4, 1024), gemma4(42, 2, None, 512, 18)


class RatioStore(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        target = patch("server.modules.constants.LLM_TOKEN_RATIOS_FILE", Path(directory.name) / "ratios.json")
        target.start()
        self.addCleanup(target.stop)


class TokenEstimateTests(RatioStore):
    def test_the_old_estimate_was_two_to_two_and_a_half_times_the_gemma_prompt(self) -> None:
        local = [call for call in CALLS if call["runtime"] != "anthropic"]
        over = sum(old_estimate(call["characters"]) / call["promptTokens"] for call in local) / len(local)
        self.assertGreater(over, 2.0)
        self.assertLess(over, 2.6)
        ratios = [call["promptTokens"] / call["characters"] for call in local]
        self.assertEqual((round(min(ratios), 3), round(max(ratios), 3)), (0.389, 0.625))

    def test_replayed_learning_stays_inside_the_safety_margin(self) -> None:
        short, over = [], []
        for call in CALLS:
            ratio = tokens_per_character(PROVIDER[call["runtime"]], call["model"])
            estimate = max(256, math.ceil(call["characters"] * ratio) + 128)
            if call["runtime"] == "anthropic":
                self.assertEqual(estimate, old_estimate(call["characters"]))  # cloud keeps 1.15
            else:
                over.append(estimate / call["promptTokens"])
                if estimate < call["promptTokens"]:
                    short.append(call["promptTokens"] - estimate)
            record_token_sample(call["model"], call["characters"], call["promptTokens"])
        self.assertLessEqual(len(short), 2)
        self.assertLess(max(short), 1024)
        self.assertLess(sum(over) / len(over), 1.3)

    def test_family_default_learning_and_rejected_samples(self) -> None:
        path = "C:\\Users\\someone\\models\\gemma-4-26B-A4B-it-Q4_0.gguf"
        self.assertEqual(tokens_per_character("scena-local", path), 0.70)
        self.assertEqual(tokens_per_character("ollama", "qwen3:8b"), 1.15)
        self.assertEqual(tokens_per_character("ollama", "gemma4:31b-cloud"), 1.15)
        self.assertFalse(record_token_sample(path, 900, 450))  # too short to measure the ratio
        self.assertFalse(record_token_sample(path, 10_000, 300))  # a fixture or an uncached-only count
        for tokens in (5000, 5200, 5400):
            self.assertTrue(record_token_sample(path, 10_000, tokens))
        self.assertEqual(tokens_per_character("scena-local", "gemma-4-26b-a4b-it-q4_0.gguf"), round(0.54 * 1.05, 4))
        self.assertEqual(tokens_per_character("openai", path), 1.15)

    def test_estimator_reads_the_active_profile_ratio(self) -> None:
        from server.registry import deps
        user = {"text": "あ" * 1000}
        deps.DRAFT_LLM_THREAD_CONTEXT.capability_profile = {"tokensPerCharacter": 0.5}
        self.addCleanup(setattr, deps.DRAFT_LLM_THREAD_CONTEXT, "capability_profile", None)
        characters = llm_token_ratio.prompt_characters("", user)
        self.assertEqual(deps.estimate_llm_input_tokens("", user), math.ceil(characters * 0.5) + 128)


class KvLayoutTests(unittest.TestCase):
    def test_local_gemma4_configs(self) -> None:
        self.assertEqual(kv_token_layout(GEMMA4_26B), KvLayout(20 * 1024, 25 * 2 * 8 * 256 * 1024 * 2))
        self.assertEqual(kv_token_layout(GEMMA4_31B).bytes_per_token, 80 * 1024)
        self.assertEqual(kv_token_layout(GEMMA4_E4B), KvLayout(16 * 1024, 20 * 2 * 2 * 256 * 512 * 2))
        self.assertIsNone(kv_token_layout({}))

    def test_gguf_metadata_layout(self) -> None:
        values = {"general.architecture": "gemma4", "gemma4.block_count": 6,
                  "gemma4.attention.head_count_kv": [8, 8, 8, 8, 8, 2], "gemma4.attention.key_length": 512,
                  "gemma4.attention.value_length": 512, "gemma4.attention.key_length_swa": 256,
                  "gemma4.attention.value_length_swa": 256, "gemma4.attention.sliding_window": 1024,
                  "gemma4.attention.sliding_window_pattern": [True] * 5 + [False]}
        self.assertEqual(kv_layout_from_gguf(values), KvLayout(2 * 1024 * 2, 5 * 8 * 512 * 2 * (1024 + 512)))
        unknown_pattern = {**values, "gemma4.attention.sliding_window_pattern": None}
        self.assertEqual(kv_layout_from_gguf(unknown_pattern).fixed_bytes, 0)  # every layer counted as full
        self.assertIsNone(kv_layout_from_gguf({"general.architecture": "gemma4"}))
        llama = {"general.architecture": "llama", "llama.block_count": 32, "llama.attention.head_count_kv": 8,
                 "llama.embedding_length": 4096, "llama.attention.head_count": 32}
        self.assertEqual(kv_layout_from_gguf(llama), KvLayout(32 * 8 * 256 * 2, 0))  # 128 KiB, the old flat value


class MachineCeilingTests(unittest.TestCase):
    """Worked cases for ordinary machines (computed, not measured on such machines)."""

    def test_sixteen_gigabyte_mac_with_gemma4_e4b(self) -> None:
        ceiling = memory_context_ceiling(kv_token_layout(GEMMA4_E4B), total=16 * GIB, available=10 * GIB,
                                         model_bytes=int(4.8 * GIB), reserve_bytes=3 * GIB, maximum=32768)
        self.assertEqual(ceiling, 8192)  # the RAM table gave 4,096

    def test_thirty_two_gigabyte_mac_with_gemma4_26b(self) -> None:
        ceiling = memory_context_ceiling(kv_token_layout(GEMMA4_26B), total=32 * GIB, available=24 * GIB,
                                         model_bytes=int(14.3 * GIB), reserve_bytes=4 * GIB, maximum=32768)
        self.assertEqual(ceiling, 32768)  # the RAM table gave 8,192

    def test_no_headroom_keeps_the_minimum_and_unknown_layout_has_no_ceiling(self) -> None:
        layout = kv_token_layout(GEMMA4_31B)
        self.assertEqual(memory_context_ceiling(layout, total=32 * GIB, available=20 * GIB,
                                                model_bytes=18 * GIB, reserve_bytes=0), 4096)
        self.assertIsNone(memory_context_ceiling(None, total=32 * GIB, available=20 * GIB, model_bytes=0))
        self.assertIsNone(memory_context_ceiling(layout, total=None, available=None, model_bytes=0))


class JobNeedTests(unittest.TestCase):
    def test_projected_need_covers_every_recorded_local_job(self) -> None:
        jobs: dict[str, list[dict]] = {}
        for call in CALLS:
            if call["runtime"] != "anthropic" and call["targetMinutes"] in TARGETS:
                jobs.setdefault(call["job"], []).append(call)
        sizes: dict[float, set[int]] = {}
        checked = 0
        for calls in jobs.values():
            if any((call["maxTokens"] or 0) > 5120 for call in calls):
                continue  # the removed whole-remainder rule (one call reserved 6,223-35,445 tokens)
            ratio = max(call["promptTokens"] / call["characters"] for call in calls) * 1.05
            peak = max(call["promptTokens"] + (call["maxTokens"] or 0) for call in calls) + 1024
            need = draft_job_need(ratio, TARGETS[calls[0]["targetMinutes"]])
            self.assertGreaterEqual(need, peak, calls[0]["job"])
            sizes.setdefault(calls[0]["targetMinutes"], set()).add(smallest_context_for(need))
            checked += 1
        self.assertGreaterEqual(checked, 25)
        # One standard size above the real need at most: the estimate keeps its margin (recorded peaks: 1-5 minutes
        # 6.7-9.5k, 30 minutes 12.9-14.6k tokens).
        self.assertEqual(sizes, {1.0: {8192, 16384}, 3.0: {16384}, 5.0: {16384}, 30.0: {16384, 32768}})


if __name__ == "__main__":
    unittest.main()
