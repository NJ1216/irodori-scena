"""Qwen4-35B-A3B on built-in oMLX: the machine context ceiling from the recorded 2026-12-12 JST failure.

Recorded in scena-data/local-llm/logs/omlx.log (start at 14:31 JST, before the failing AI draft and theme
suggestions): total=128.00 GiB, available=47.33 GiB (psutil), model=29.93 GiB, tts_reserve=5.75 GiB, hot cache 0.
A second oMLX from a comparison run (about 19 GB, started 14:27 JST) held memory then, so the reading was real:
the 4,096 ceiling and the failure are reproduced as correct behaviour for that reading.
"""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import app as _app  # noqa: F401
from server.modules import macos_memory, memory_metrics, omlx_hot_cache
from server.modules.omlx_hot_cache_sizing import GIB, kv_token_layout
from server.registry import deps

# Fields of lmstudio-community/Qwen4-35B-A3B-MLX-4bit config.json that decide the KV layout (text model nested,
# 30 Gated DeltaNet layers with a fixed state, 10 full-attention layers with 2 KV heads of 256).
QWEN4_35B = {"model_type": "qwen4_moe", "text_config": {
    "num_hidden_layers": 40, "num_key_value_heads": 2, "num_attention_heads": 16, "head_dim": 256,
    "hidden_size": 2048, "full_attention_interval": 4, "linear_num_key_heads": 16, "linear_num_value_heads": 32,
    "linear_key_head_dim": 128, "linear_value_head_dim": 128, "linear_conv_kernel_dim": 4, "dtype": "bfloat16",
    "max_position_embeddings": 1048576, "partial_rotary_factor": 0.25,
    "layer_types": ["full_attention" if index % 4 == 3 else "linear_attention" for index in range(40)],
}}
TOTAL = 128 * GIB
PSUTIL_AVAILABLE = int(47.33 * GIB)
MODEL = int(29.93 * GIB)
TTS = int(5.75 * GIB)
THEME_SUGGESTION_INPUT = 3168  # inputTokenEstimate of the theme-suggestion record in the same session


class Qwen4ContextCeilingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        Path(self.directory.name, "config.json").write_text(json.dumps(QWEN4_35B), encoding="utf-8")

    def _ceiling(self, reclaimable: int | None, level: int | None) -> int | None:
        with (
            patch.object(omlx_hot_cache, "_MEASURED", None),
            patch.object(omlx_hot_cache, "_model_dir", return_value=Path(self.directory.name)),
            patch.object(omlx_hot_cache, "_model_bytes", return_value=MODEL),
            patch.object(omlx_hot_cache, "tts_reserve_bytes", return_value=TTS),
            patch.object(memory_metrics, "_physical_memory", return_value=(TOTAL, PSUTIL_AVAILABLE)),
            patch.object(macos_memory, "reclaimable_page_bytes", return_value=reclaimable),
            patch.object(macos_memory, "kernel_free_percent", return_value=level),
        ):
            return omlx_hot_cache.omlx_context_ceiling("external-9df8c056fd57fe3c72b0f046", {"memoryGuard": "safe"})

    def test_nested_hybrid_config_counts_only_full_attention_layers_per_token(self) -> None:
        layout = kv_token_layout(QWEN4_35B)
        assert layout is not None
        self.assertEqual(layout.bytes_per_token, 10 * 2 * 2 * 256 * 2)  # 20 KiB per token
        self.assertEqual(layout.fixed_bytes, 30 * (32 * 128 * 128 * 4 + 3 * (2 * 16 * 128 + 32 * 128) * 2))

    def test_recorded_reading_gives_the_4096_floor_and_the_failure(self) -> None:
        # Memory held by the other oMLX is active anonymous memory: no file-cache correction applies.
        self.assertEqual(self._ceiling(None, None), 4096)
        self.assertEqual(self._ceiling(int(40 * GIB), 66), 4096)
        with self.assertRaisesRegex(RuntimeError, "Context上限へ収まりません"):
            deps.select_draft_job_context(ceiling=4096, prompt_tokens=THEME_SUGGESTION_INPUT, target_characters=835)

    def test_droppable_file_cache_raises_the_ceiling(self) -> None:
        # Synthetic: the same psutil reading, but 70 GiB of it is free pages plus just-read weight files.
        self.assertEqual(self._ceiling(int(70 * GIB), 66), 32768)
        plan = deps.select_draft_job_context(ceiling=32768, prompt_tokens=THEME_SUGGESTION_INPUT,
                                             target_characters=835)
        self.assertGreaterEqual(plan["effectiveContext"], 8192)


if __name__ == "__main__":
    unittest.main()
