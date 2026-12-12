from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import app as _app  # noqa: F401
from server.modules import omlx_hot_cache
from server.modules.omlx_hot_cache_sizing import (
    BLOCK_MARGIN, GIB, MIB, SMALL_CACHE_BYTES, GUARD_SHARE, MemoryInputs, kv_block_profile, size_hot_cache,
)

REAL_GEMMA_CONFIG = Path(os.getenv("SCENA_GEMMA4_31B_CONFIG") or Path(__file__).resolve().parents[1]
                         / "scena-data/local-llm/models/mlx-community--gemma-4-31b-it-nvfp4/config.json")
# Fields of mlx-community/gemma-4-31b-it-nvfp4 config.json (text_config) that decide the KV layout.
GEMMA4_31B = {"text_config": {
    "num_hidden_layers": 60, "num_key_value_heads": 16, "head_dim": 256, "num_global_key_value_heads": 4,
    "global_head_dim": 512, "attention_k_eq_v": True, "sliding_window": 1024, "num_kv_shared_layers": 0,
    "dtype": "bfloat16", "num_attention_heads": 32, "hidden_size": 5376,
    "layer_types": ["full_attention" if index % 6 == 5 else "sliding_attention" for index in range(60)],
}, "quantization": {"group_size": 16, "bits": 4, "mode": "nvfp4"}}
# Typical shapes: Gemma 3 4B and 12B (sliding window 1024, every sixth layer global) and a full-attention 8B.
GEMMA3_4B = {"text_config": {"num_hidden_layers": 34, "num_key_value_heads": 4, "head_dim": 256,
                             "sliding_window": 1024, "sliding_window_pattern": 6, "torch_dtype": "bfloat16"}}
GEMMA3_12B = {"text_config": {"num_hidden_layers": 48, "num_key_value_heads": 8, "head_dim": 256,
                              "sliding_window": 1024, "sliding_window_pattern": 6, "torch_dtype": "bfloat16"}}
QWEN3_8B = {"num_hidden_layers": 36, "num_key_value_heads": 8, "head_dim": 128, "num_attention_heads": 32,
            "sliding_window": None, "use_sliding_window": False, "torch_dtype": "bfloat16"}
QWEN3_NEXT = {"num_hidden_layers": 48, "num_key_value_heads": 2, "head_dim": 256, "full_attention_interval": 4,
              "linear_num_value_heads": 32, "linear_num_key_heads": 16, "linear_key_head_dim": 128,
              "linear_value_head_dim": 128, "linear_conv_kernel_dim": 4, "torch_dtype": "bfloat16"}
WEIGHTS = {"4b": 2.5 * GIB, "8b": 4.6 * GIB, "12b": 7.0 * GIB, "31b": 18.0 * GIB}
TTS = int(1.96e9 * 1.3)  # v4.1 Small FP16 on disk times the working-set factor


def memory(total_gib: int, model: float, tts: int = TTS) -> MemoryInputs:
    # Free memory before the model loads: macOS and the app take about 4 GiB, at least a quarter on small Macs.
    available = int(total_gib * GIB - max(4 * GIB, total_gib * GIB // 4))
    return MemoryInputs(total_gib * GIB, available, int(model), tts)


def block_bytes(profile) -> int:
    return math.ceil(profile.bytes_per_block * BLOCK_MARGIN)


class KvBlockProfileTests(unittest.TestCase):
    def test_gemma4_31b_blocks_follow_the_sliding_window(self) -> None:
        profile = kv_block_profile(GEMMA4_31B)
        self.assertEqual((profile.block_tokens, profile.sliding_layers, profile.full_layers), (1024, 50, 10))
        # 50 sliding layers x K,V x 16 heads x 256 dims x 1,024-token window + 10 full layers x K,V x 4 x 512 x 1,024, bf16
        self.assertEqual(profile.bytes_per_block, 50 * 16 * MIB + 10 * 8 * MIB)

    def test_fixture_matches_the_installed_model_config(self) -> None:
        if not REAL_GEMMA_CONFIG.is_file():
            self.skipTest("Gemma 4 31B is not installed in scena-data")
        real = json.loads(REAL_GEMMA_CONFIG.read_text(encoding="utf-8"))
        self.assertEqual(kv_block_profile(real), kv_block_profile(GEMMA4_31B))

    def test_recorded_runtime_block_counts_match_the_estimate(self) -> None:
        # omlx.log at shutdown: "Failed to flush 2 hot cache blocks" with hot_cache=2.00 GB and
        # "Failed to flush 9 hot cache blocks" with hot_cache=8.00 GB (Gemma 4 31B NVFP4, block_size=1024).
        size = kv_block_profile(GEMMA4_31B).bytes_per_block
        self.assertEqual(2 * GIB // size, 2)
        self.assertEqual(8 * GIB // size, 9)

    def test_typical_shapes(self) -> None:
        cases = {
            "4b": (GEMMA3_4B, 1024, 29 * 4 * MIB + 5 * 4 * MIB),
            "8b": (QWEN3_8B, 256, 36 * 2 * 8 * 128 * 256 * 2),
            "12b": (GEMMA3_12B, 1024, 48 * 8 * MIB),
        }
        for name, (config, block, size) in cases.items():
            with self.subTest(name):
                profile = kv_block_profile(config)
                self.assertEqual((profile.block_tokens, profile.bytes_per_block), (block, size))

    def test_recurrent_hybrid_uses_large_blocks_and_state_snapshots(self) -> None:
        profile = kv_block_profile(QWEN3_NEXT)
        self.assertEqual((profile.block_tokens, profile.full_layers, profile.recurrent_layers), (2048, 12, 36))
        self.assertGreater(profile.bytes_per_block, 12 * 2 * 2 * 256 * 2048 * 2)

    def test_small_window_is_aligned_like_omlx(self) -> None:
        config = {**QWEN3_8B, "use_sliding_window": True, "sliding_window": 128}
        self.assertEqual(kv_block_profile(config).block_tokens, 512)
        self.assertEqual(kv_block_profile({**config, "sliding_window": 384}).block_tokens, 768)

    def test_unknown_layout_returns_none(self) -> None:
        self.assertIsNone(kv_block_profile({}))
        self.assertIsNone(kv_block_profile({"text_config": {"num_hidden_layers": "x"}}))


class SizeHotCacheTests(unittest.TestCase):
    def test_recorded_gemma_job_keeps_its_prefix_on_the_owner_mac(self) -> None:
        # The recorded second dialogue call shared 3,808 tokens with a stored 4,096-token prompt; the 2 GB cap held
        # two 1,024-token blocks, so storing the prompt evicted its own prefix and the call reused 0 tokens.
        profile = kv_block_profile(GEMMA4_31B)
        self.assertLess(2 * GIB // block_bytes(profile), 4)
        decision = size_hot_cache(profile, memory(128, WEIGHTS["31b"]), "safe")
        self.assertGreaterEqual(decision.bytes // block_bytes(profile), 8)
        self.assertIn("8192-token job", decision.reason)

    def test_machine_sizes_and_models_stay_within_guard_and_headroom(self) -> None:
        models = {"4b": GEMMA3_4B, "8b": QWEN3_8B, "12b": GEMMA3_12B, "31b": GEMMA4_31B}
        for total in (8, 16, 32, 64, 128):
            for name, config in models.items():
                for guard in GUARD_SHARE:
                    with self.subTest(total=total, model=name, guard=guard):
                        inputs = memory(total, WEIGHTS[name])
                        decision = size_hot_cache(kv_block_profile(config), inputs, guard)
                        headroom = inputs.available - inputs.model_bytes - inputs.tts_reserve - max(2 * GIB, total * GIB // 10)
                        self.assertLessEqual(decision.bytes, max(0, min(int(total * GIB * GUARD_SHARE[guard]), headroom)))
                        self.assertGreaterEqual(decision.bytes, 0)

    def test_expected_outcomes_for_ordinary_macs(self) -> None:
        expected = [
            (8, "4b", "safe", lambda d: d.bytes <= SMALL_CACHE_BYTES),
            (8, "8b", "safe", lambda d: d.bytes == 0),
            (16, "8b", "safe", lambda d: "small cache" in d.reason and d.bytes <= SMALL_CACHE_BYTES),
            (16, "4b", "balanced", lambda d: "job prompt" in d.reason),
            (32, "8b", "safe", lambda d: "8192-token job" in d.reason and d.bytes < 2 * GIB),
            (32, "12b", "safe", lambda d: d.bytes == 0),
            (32, "31b", "aggressive", lambda d: d.bytes == 0),  # 18 GB of weights leave no room next to TTS
            (64, "31b", "safe", lambda d: d.bytes == 0),  # 4 of 8 blocks would keep no prefix
            (64, "31b", "balanced", lambda d: d.blocks == 8),
            (128, "8b", "aggressive", lambda d: d.bytes == 32 * block_bytes(kv_block_profile(QWEN3_8B))),
        ]
        models = {"4b": GEMMA3_4B, "8b": QWEN3_8B, "12b": GEMMA3_12B, "31b": GEMMA4_31B}
        for total, name, guard, check in expected:
            with self.subTest(total=total, model=name, guard=guard):
                decision = size_hot_cache(kv_block_profile(models[name]), memory(total, WEIGHTS[name]), guard)
                self.assertTrue(check(decision), decision)

    def test_partial_fit_falls_back_to_the_small_tier(self) -> None:
        # 32 GB, safe, Gemma 4 31B: the guard cap holds 2 of the 8 blocks an 8k request needs. Oldest-first eviction
        # would drop the request's own prefix, so a 2-block cache only holds RAM; the small tier cannot hold a block.
        inputs = MemoryInputs(32 * GIB, 30 * GIB, int(WEIGHTS["31b"]), 0)
        profile = kv_block_profile(GEMMA4_31B)
        self.assertGreaterEqual(int(32 * GIB * GUARD_SHARE["safe"]) // block_bytes(profile), 2)
        decision = size_hot_cache(profile, inputs, "safe", job_tokens=8192)
        self.assertIn("8192-token request does not fit", decision.reason)
        self.assertLessEqual(decision.bytes, SMALL_CACHE_BYTES)
        self.assertEqual(decision.bytes, 0)

    def test_planned_request_that_fits_gets_its_whole_size(self) -> None:
        inputs = MemoryInputs(32 * GIB, 30 * GIB, int(WEIGHTS["31b"]), 0)
        decision = size_hot_cache(kv_block_profile(GEMMA4_31B), inputs, "safe", job_tokens=2000)
        self.assertEqual((decision.blocks, decision.block_tokens), (2, 1024))

    def test_sliding_model_without_room_for_two_blocks_turns_the_cache_off(self) -> None:
        inputs = MemoryInputs(64 * GIB, 26 * GIB, int(WEIGHTS["31b"]), TTS)
        decision = size_hot_cache(kv_block_profile(GEMMA4_31B), inputs, "safe")
        self.assertEqual(decision.bytes, 0)
        self.assertIn("off", decision.reason)

    def test_full_attention_model_gets_a_small_cache_when_job_reuse_cannot_fit(self) -> None:
        profile = kv_block_profile(QWEN3_8B)
        available = int(4.6 * GIB) + TTS + 2 * GIB + 300 * MIB  # 300 MiB of headroom: fewer than 2,048 tokens
        decision = size_hot_cache(profile, MemoryInputs(16 * GIB, available, int(4.6 * GIB), TTS), "aggressive")
        self.assertIn("small cache", decision.reason)
        self.assertLessEqual(decision.bytes, min(SMALL_CACHE_BYTES, 300 * MIB))
        self.assertGreaterEqual(decision.blocks, 2)

    def test_tts_reserve_shrinks_the_cache(self) -> None:
        profile = kv_block_profile(QWEN3_8B)
        without = size_hot_cache(profile, MemoryInputs(16 * GIB, 10 * GIB, int(WEIGHTS["8b"]), 0), "aggressive")
        with_tts = size_hot_cache(profile, MemoryInputs(16 * GIB, 10 * GIB, int(WEIGHTS["8b"]), TTS), "aggressive")
        self.assertIn("8192-token job", without.reason)
        self.assertIn("small cache", with_tts.reason)
        self.assertLess(with_tts.bytes, without.bytes)

    def test_short_context_limit_needs_fewer_blocks(self) -> None:
        decision = size_hot_cache(kv_block_profile(QWEN3_8B), memory(64, WEIGHTS["8b"]), "safe", job_tokens=4096)
        self.assertEqual(decision.blocks, 16)

    def test_unknown_inputs_use_a_small_cache(self) -> None:
        self.assertEqual(size_hot_cache(None, memory(32, WEIGHTS["8b"]), "safe").bytes, SMALL_CACHE_BYTES)
        unknown = size_hot_cache(kv_block_profile(QWEN3_8B), MemoryInputs(None, None, 0, 0), "safe")
        self.assertEqual(unknown.bytes, SMALL_CACHE_BYTES)
        self.assertEqual(size_hot_cache(None, memory(8, WEIGHTS["8b"]), "safe").bytes, 0)


class DecideHotCacheTests(unittest.TestCase):
    def test_reads_the_model_config_and_weights_and_logs_the_reason(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory) / "models" / "qwen3-8b"
            model.mkdir(parents=True)
            (model / "config.json").write_text(json.dumps(QWEN3_8B), encoding="utf-8")
            with open(model / "model.safetensors", "wb") as weights:
                weights.truncate(4 * GIB)
            with (
                patch("server.modules.constants.LOCAL_LLM_ROOT", Path(directory)),
                patch("server.modules.memory_metrics.physical_memory", return_value=(32 * GIB, 28 * GIB)),
                patch.object(omlx_hot_cache, "tts_reserve_bytes", return_value=0),
                self.assertLogs(omlx_hot_cache.LOGGER, "INFO") as logs,
            ):
                decision, message = omlx_hot_cache.decide_hot_cache("qwen3-8b", {"contextLimit": 4096}, "safe")
            self.assertEqual(decision.blocks, 16)
            self.assertEqual(omlx_hot_cache.current_hot_cache_bytes(), decision.bytes)
            self.assertIn("model=4.00 GiB", message)
            self.assertIn("job prompt", logs.output[0])

    def model_root(self, directory: str, config: dict) -> Path:
        model = Path(directory) / "models" / "m"
        model.mkdir(parents=True)
        (model / "config.json").write_text(json.dumps(config), encoding="utf-8")
        return model

    def decide(self, directory: str, settings: dict, registry: dict | None = None, mtp: int = 0):
        with (
            patch("server.modules.constants.LOCAL_LLM_ROOT", Path(directory)),
            patch("server.modules.memory_metrics.physical_memory", return_value=(64 * GIB, 60 * GIB)),
            patch("server.modules.llm_registry.read_llm_registry", return_value=registry or {"cards": []}),
            patch("server.modules.mtp_assets.mtp_asset_status", return_value={"diskBytes": mtp}),
            patch.object(omlx_hot_cache, "tts_reserve_bytes", return_value=0),
        ):
            return omlx_hot_cache.decide_hot_cache("m", settings, "safe")

    def test_model_without_safetensors_uses_catalog_size_then_folder_size(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            model = self.model_root(directory, QWEN3_8B)
            with open(model / "weights.npz", "wb") as weights:
                weights.truncate(GIB)
            card = {"modelId": "m", "localMetadata": {"diskBytes": 5 * GIB}}
            _decision, message = self.decide(directory, {}, {"cards": [card]})
            self.assertIn("model=5.00 GiB", message)
            _decision, message = self.decide(directory, {})
            self.assertIn("model=1.00 GiB", message)

    def test_settings_change_restarts_only_when_the_size_changes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.model_root(directory, QWEN3_8B)
            decision, _message = self.decide(directory, {})
            self.assertEqual(decision.blocks, 32)
            with (
                patch("server.modules.constants.LOCAL_LLM_ROOT", Path(directory)),
                patch("server.modules.llm_registry.read_llm_registry", return_value={"cards": []}),
                patch("server.modules.mtp_assets.mtp_asset_status", return_value={"diskBytes": GIB}),
                patch("server.modules.memory_metrics.physical_memory", side_effect=AssertionError("not re-measured")),
            ):
                self.assertFalse(omlx_hot_cache.hot_cache_needs_restart("m", {}, "safe"))
                self.assertFalse(omlx_hot_cache.hot_cache_needs_restart("m", {"mtp": True}, "safe"))  # same size
                self.assertTrue(omlx_hot_cache.hot_cache_needs_restart("m", {"contextLimit": 4096}, "safe"))
                self.assertTrue(omlx_hot_cache.hot_cache_needs_restart("other", {}, "safe"))
            # MTP that leaves too little headroom for the whole request changes the size.
            with (
                patch("server.modules.constants.LOCAL_LLM_ROOT", Path(directory)),
                patch("server.modules.llm_registry.read_llm_registry", return_value={"cards": []}),
                patch("server.modules.mtp_assets.mtp_asset_status", return_value={"diskBytes": 54 * GIB}),
            ):
                self.assertTrue(omlx_hot_cache.hot_cache_needs_restart("m", {"mtp": True}, "safe"))

    def test_resident_tts_needs_no_extra_reserve(self) -> None:
        with patch("server.modules.resource_coordinator.memory_ownership", return_value={"ttsResident": True}):
            self.assertEqual(omlx_hot_cache.tts_reserve_bytes(), 0)
        with (
            patch("server.modules.resource_coordinator.memory_ownership", return_value={"ttsResident": False}),
            patch("server.modules.tts_registry.selected_tts_runtime", return_value=None),
        ):
            self.assertEqual(omlx_hot_cache.tts_reserve_bytes(), omlx_hot_cache.DEFAULT_TTS_RESERVE)


if __name__ == "__main__":
    unittest.main()
