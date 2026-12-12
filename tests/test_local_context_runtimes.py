"""Runtime application of the local context size (2026-12-11): llama.cpp start/restart, Ollama grow-only, and the
draft yield records merged across context sizes. No real LLM or Ollama is contacted."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app  # noqa: F401
from server.modules import local_llm_runtime
from server.modules.llama_cpp_context import keep_running_context, select_context_size
from server.modules.local_context_capacity import KvLayout
from server.modules.ollama_memory import memory_ceiling
from server.modules.ollama_context import resolve_ollama_context
from server.registry import deps

GIB = 1024 ** 3


def _text(value: str) -> bytes:
    encoded = value.encode()
    return struct.pack("<Q", len(encoded)) + encoded


def _entry(key: str, value) -> bytes:
    if isinstance(value, str):
        return _text(key) + struct.pack("<I", 8) + _text(value)
    if isinstance(value, list):
        kind, packed = (7, b"".join(struct.pack("<?", item) for item in value)) if isinstance(value[0], bool) \
            else (4, b"".join(struct.pack("<I", item) for item in value))
        return _text(key) + struct.pack("<I", 9) + struct.pack("<IQ", kind, len(value)) + packed
    return _text(key) + struct.pack("<I", 4) + struct.pack("<I", value)


# Gemma 4 26B-A4B shape: 30 layers, every sixth full attention (2 KV heads x 512), the rest sliding (8 x 256, 1,024).
GEMMA4_26B_GGUF = {
    "general.architecture": "gemma4", "gemma4.block_count": 30,
    "gemma4.attention.head_count_kv": [2 if index % 6 == 5 else 8 for index in range(30)],
    "gemma4.attention.key_length": 512, "gemma4.attention.value_length": 512,
    "gemma4.attention.key_length_swa": 256, "gemma4.attention.value_length_swa": 256,
    "gemma4.attention.sliding_window": 1024,
    "gemma4.attention.sliding_window_pattern": [index % 6 != 5 for index in range(30)],
}


class LlamaCppContextSizeTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "gemma-4-26B-A4B-it-Q4_0.gguf"
        entries = b"".join(_entry(key, value) for key, value in GEMMA4_26B_GGUF.items())
        path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, len(GEMMA4_26B_GGUF)) + entries)
        self.metadata = {"files": [str(path)], "diskBytes": int(14.5 * GIB), "modelContextLimit": 262144}

    def test_cpu_uses_the_model_kv_size_instead_of_128_kib_per_token(self) -> None:
        # 18 GiB free: 1.5 GiB after the weights and the 2 GiB margin. 128 KiB/token allowed only 8,192.
        self.assertEqual(select_context_size(self.metadata, "cpu", available_bytes=18 * GIB), 32768)
        unknown = {**self.metadata, "files": [str(Path(self.metadata["files"][0]).with_name("missing.gguf"))]}
        self.assertEqual(select_context_size(unknown, "cpu", available_bytes=18 * GIB), 8192)

    def test_a_larger_job_need_raises_the_start_size_only_when_needed(self) -> None:
        self.assertEqual(select_context_size(self.metadata, "cuda", available_bytes=12 * GIB, required=14_000), 32768)
        self.assertEqual(select_context_size(self.metadata, "cuda", available_bytes=12 * GIB, required=40_000), 65536)
        self.assertEqual(select_context_size(self.metadata, "cpu", 32768, available_bytes=64 * GIB, required=40_000),
                         32768)  # the manual limit still wins

    def test_a_running_context_that_holds_the_need_is_kept(self) -> None:
        self.assertTrue(keep_running_context(65536, 14_000, None, None))  # never restarted to shrink
        self.assertTrue(keep_running_context(65536, None, None, None))  # a caller without a need (pronunciation)
        self.assertTrue(keep_running_context(32768, 32768, None, None))
        self.assertFalse(keep_running_context(32768, 40_000, None, None))
        self.assertFalse(keep_running_context(None, 14_000, None, None))
        self.assertFalse(keep_running_context(65536, None, 16384, None))  # the manual limit changed: select again

    def test_a_load_without_a_need_does_not_restart_a_grown_runtime(self) -> None:
        """Review 2026-12-11: after a 60-minute draft grew llama.cpp to 65,536, a pronunciation or model-test load
        without a need selected 32,768 and stop_local_llm() restarted the runtime in the middle of the job."""
        process = type("Running", (), {"poll": lambda self: None})()
        state = {"RUNTIME_PROCESS": process, "LOADED_MODEL": "model", "RUNTIME_BACKEND": "cuda",
                 "RUNTIME_ID": "llama.cpp-b1-cuda", "RUNTIME_CONTEXT_SIZE": 65536, "RUNTIME_MANUAL_LIMIT": None}
        with patch.multiple(local_llm_runtime, **state), \
                patch.object(local_llm_runtime, "stop_local_llm") as stop, \
                patch.object(local_llm_runtime, "local_llm_status", return_value={"contextSize": 65536}), \
                patch("server.modules.resource_coordinator.acquire_llm_memory"), \
                patch("server.modules.llama_cpp_runtime.llama_cpp_runtime_status", return_value={"ready": True}), \
                patch("server.modules.llm_registry.read_llm_registry", return_value={"cards": [
                    {"modelId": "model", "runtimeId": "llama.cpp-b1-cuda", "localMetadata": self.metadata}]}), \
                patch("server.modules.llama_cpp_context.available_memory_bytes", return_value=10 * GIB):
            status = local_llm_runtime._load_windows_llm("model", {"backend": "cuda"})
        stop.assert_not_called()
        self.assertEqual(status["contextSize"], 65536)


class OllamaGrowOnlyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.request = deps.DraftRequest(provider="ollama", base_url="http://127.0.0.1:11434/v1", model="gemma4:12b",
                                         character_ids=["a"], target_minutes=5, theme="t")
        self.settings = {}
        for target in (patch("server.modules.llm_registry.resolve_llm_settings", side_effect=lambda *_: self.settings),
                       patch("server.modules.ollama_memory.ollama_context_cap", side_effect=lambda _r: self.cap)):
            target.start()
            self.addCleanup(target.stop)
        self.cap = None

    def resolve(self, running, required, model_limit=131072):
        with patch("server.modules.ollama_context.load_ollama_allocation",
                   side_effect=lambda _request, *, context=None, should_cancel=None: context or 4096) as load:
            allocation = resolve_ollama_context(self.request, model_limit, running, required=required)
        return allocation, [call.kwargs.get("context") for call in load.call_args_list]

    def test_a_cold_model_is_loaded_at_the_job_size_not_ollamas_default(self) -> None:
        allocation, loads = self.resolve(None, 12_000)
        self.assertEqual((loads, allocation["jobContext"]), ([16384], 16384))

    def test_a_larger_running_allocation_is_kept_without_reload(self) -> None:
        allocation, loads = self.resolve(262144, 12_000)
        self.assertEqual((loads, allocation["jobContext"]), ([], 131072))
        _allocation, loads = self.resolve(8192, 7_000)
        self.assertEqual(loads, [])

    def test_a_small_default_grows_once_within_the_machine(self) -> None:
        _allocation, loads = self.resolve(4096, 12_000)
        self.assertEqual(loads, [16384])
        self.cap = 8192
        allocation, loads = self.resolve(4096, 12_000)
        self.assertEqual((loads, allocation["jobContext"]), ([8192], 8192))

    def test_the_card_limit_still_wins(self) -> None:
        self.settings = {"contextLimit": 32768}
        _allocation, loads = self.resolve(16384, 12_000)
        self.assertEqual(loads, [32768])


class OllamaMemoryCeilingTests(unittest.TestCase):
    """A discrete GPU: the model and its KV in VRAM when the weights fit (speed); RAM too only when they do not."""

    LAYOUT = KvLayout(80 * 1024, GIB // 2)

    @staticmethod
    def split(vram_free: float, ram_free: float = 24) -> dict:
        return {"kind": "split", "ram": {"totalBytes": 32 * GIB, "availableBytes": int(ram_free * GIB)},
                "vram": {"totalBytes": 12 * GIB, "availableBytes": int(vram_free * GIB)}}

    def test_weights_that_fit_vram_keep_the_kv_in_vram(self) -> None:
        ceiling = memory_ceiling(self.LAYOUT, self.split(11), weights=int(7.5 * GIB), loaded=0, loaded_vram=0,
                                 tts_reserve=3 * GIB)
        self.assertEqual(ceiling, 8192)  # RAM + VRAM would have allowed 65,536 and spilled layers to the CPU

    def test_a_loaded_copy_counts_as_free_vram(self) -> None:
        ceiling = memory_ceiling(self.LAYOUT, self.split(3.5), weights=int(7.5 * GIB), loaded=int(8 * GIB),
                                 loaded_vram=int(7.5 * GIB), tts_reserve=3 * GIB)
        self.assertEqual(ceiling, 8192)

    def test_weights_larger_than_vram_use_ram_and_vram(self) -> None:
        ceiling = memory_ceiling(self.LAYOUT, self.split(11), weights=15 * GIB, loaded=0, loaded_vram=0,
                                 tts_reserve=3 * GIB)
        self.assertEqual(ceiling, 65536)

    def test_unified_memory_uses_the_whole_free_memory(self) -> None:
        unified = {"kind": "unified", "totalBytes": 32 * GIB, "availableBytes": 20 * GIB}
        self.assertEqual(memory_ceiling(self.LAYOUT, unified, weights=8 * GIB, loaded=0, loaded_vram=0,
                                        tts_reserve=3 * GIB), 65536)


class YieldRecordMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / "yield.json"
        target = patch("server.modules.constants.LLM_YIELD_PROFILES_FILE", self.file)
        target.start()
        self.addCleanup(target.stop)
        self.request = deps.DraftRequest(provider="ollama", base_url="http://127.0.0.1:11434/v1", model="gemma4:12b",
                                         character_ids=["a"], target_minutes=5, theme="t")

    @staticmethod
    def sample(accepted: int, completed: int = 2) -> dict:
        return {"requestedCharacters": 600, "acceptedCharacters": accepted, "requestedDevelopments": completed,
                "completedDevelopments": completed, "batchSize": completed}

    def test_records_split_by_context_size_are_merged(self) -> None:
        key = deps.draft_yield_profile_key(self.request)
        self.assertNotIn("16384", key)
        legacy = key.replace("draft-performance-v5:", "draft-performance-v4:").rsplit(":", 1)
        old = {f"{legacy[0]}:{context}:{legacy[1]}": {"schemaVersion": 4, "updatedAt": stamp,
                                                      "history": [self.sample(accepted)]}
               for context, stamp, accepted in ((32768, 2, 700), (16384, 1, 650), (65536, 3, 800))}
        other = {"draft-performance-v4:qwen3:ollama:16384:plain": {"schemaVersion": 4, "history": [self.sample(1)]}}
        self.file.write_text(json.dumps({**old, **other}), encoding="utf-8")
        profile = deps.draft_performance_profile(self.request)
        self.assertEqual((profile["samples"], profile["acceptedCharacters"], profile["batch"]), (3, 650, 2))
        deps.record_draft_yield(self.request, requested=600, accepted=720, requested_developments=2,
                                completed_developments=2, batch_size=2)
        payload = json.loads(self.file.read_text(encoding="utf-8"))
        self.assertEqual(sorted(payload), sorted([key, *other]))
        self.assertEqual([item["acceptedCharacters"] for item in payload[key]["history"]], [650, 700, 800, 720])


if __name__ == "__main__":
    unittest.main()
