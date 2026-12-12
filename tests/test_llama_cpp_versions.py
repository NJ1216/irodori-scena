"""Review 2026-12-12 (C1): moving the Windows recommendation to a new llama.cpp build must not
strand cards bound to the previous one; each card loads its saved version from its own folder."""
from __future__ import annotations

import scena_test_isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

import server.app  # noqa: F401
from server.modules import llama_cpp_runtime as runtime
from server.modules import llama_cpp_server, llama_cpp_versions as versions, llm_runtime_binding as binding
from server.modules import local_llm_runtime, model_runtime_jobs as jobs

OLD = "b10647"


class Stop(BaseException):
    pass


def install(root: Path, version: str, backend: str) -> Path:
    folder = root / "runtimes" / "llama.cpp" / f"{version}-{backend}"
    folder.mkdir(parents=True)
    (folder / "llama-server.exe").write_bytes(b"exe")
    (folder / ".ready").write_text("ready\n")
    return folder


class LlamaCppVersionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.model = self.root / "model.gguf"
        self.model.write_bytes(b"gguf")
        self.current = runtime._manifest()["version"]
        self.cards: list[dict] = []
        for target in (patch("server.modules.constants.LOCAL_LLM_ROOT", self.root),
                       patch.object(jobs.sys, "platform", "win32"), patch.object(binding.sys, "platform", "win32"),
                       patch.object(runtime, "selected_backend", return_value="cuda"),
                       patch.object(runtime, "recommended_backend", return_value="cuda"),
                       patch.object(runtime, "nvidia_available", return_value=True),
                       patch("server.modules.llm_registry.read_llm_registry", side_effect=lambda: {"cards": self.cards}),
                       patch.object(local_llm_runtime, "local_llm_status", return_value={"runtimeId": None}),
                       patch.object(runtime, "install_llama_cpp_runtime",
                                    side_effect=AssertionError("must not download"))):
            target.start()
            self.addCleanup(target.stop)

    def card(self, runtime_id: str | None, model_id: str = "model") -> dict:
        card = {"id": f"card-{len(self.cards)}", "source": "managed", "modelId": model_id,
                "localMetadata": {"format": "GGUF", "backend": "cuda", "files": [str(self.model)]}}
        if runtime_id:
            card["runtimeId"] = runtime_id
        self.cards.append(card)
        return card

    def test_catalog_retains_the_previous_release_with_sizes_and_hashes(self):
        spec = versions.version_spec(runtime._manifest(), OLD)
        self.assertEqual(spec["required"], ["llama-server.exe", "LICENSE"])
        for item in [*spec["backends"]["cpu"]["artifacts"], *spec["backends"]["cuda"]["artifacts"]]:
            self.assertIn(f"/{OLD}/", item["url"])
            self.assertRegex(item["sha256"], r"^[0-9a-f]{64}$")
            self.assertGreater(item["size"], 0)
        self.assertTrue(runtime.llama_cpp_version_known(OLD))
        self.assertFalse(runtime.llama_cpp_version_known("b1"))
        with self.assertRaises(HTTPException):
            runtime._spec("b1")

    def test_upgrade_keeps_a_b10647_card_ready_and_loads_it_without_download(self):
        old = install(self.root, OLD, "cuda")
        card = self.card(f"llama.cpp-{OLD}-cuda")
        status = jobs.model_runtime_status(card)
        self.assertEqual((status["state"], status["version"], status["recommended"]), ("ready", OLD, False))
        job = {"cardId": card["id"], "runtimeId": card["runtimeId"]}
        with patch("server.modules.llm_registry.resolve_llm_card", return_value=card), \
                patch.object(jobs, "_update"):
            jobs._ensure(job, jobs.threading.Event())  # install_llama_cpp_runtime raises if it is called
        arguments, log = llama_cpp_server.command("model", 1, "key", "cuda", 4096, OLD)
        log.close()
        self.assertEqual(arguments[0], str(old / "llama-server.exe"))
        spawned = {}

        def spawn(*args, **kwargs):
            spawned.update(kwargs)
            raise Stop

        with patch.object(local_llm_runtime, "RUNTIME_PROCESS", None), \
                patch("server.modules.resource_coordinator.acquire_llm_memory"), \
                patch("server.modules.llama_cpp_context.available_memory_bytes", return_value=None), \
                patch("server.modules.llama_cpp_context.select_context_size", return_value=32768), \
                patch.object(llama_cpp_server, "spawn", side_effect=spawn), self.assertRaises(Stop):
            local_llm_runtime._load_windows_llm("model", {"backend": "cuda"})
        self.assertEqual(spawned["version"], OLD)

    def test_mixed_cards_each_use_their_own_version_and_new_cards_get_the_recommendation(self):
        old, new = install(self.root, OLD, "cuda"), install(self.root, self.current, "cuda")
        self.assertEqual(binding.recommended_id(), f"llama.cpp-{self.current}-cuda")
        for runtime_id, folder in ((f"llama.cpp-{OLD}-cuda", old), (binding.recommended_id(), new)):
            card = self.card(runtime_id)
            version = runtime.card_runtime_version(card["runtimeId"], "cuda")
            self.assertEqual(runtime.llama_cpp_runtime_status("cuda", version)["path"], str(folder))
        self.assertEqual(runtime.llama_cpp_runtime_status("cuda")["installedVersions"], [self.current, OLD])

    def test_legacy_cards_without_a_llama_binding_keep_the_installed_version(self):
        install(self.root, OLD, "cuda")
        registry = {"cards": [{"source": "managed", "runtimeId": "scena-legacy",
                               "localMetadata": {"backend": "cuda", "omlxVersion": "scena-legacy"}},
                              {"source": "managed", "localMetadata": {"backend": "cuda"}},
                              {"source": "ollama", "runtimeId": "x"}]}
        binding.migrate_bindings(registry)
        first, second, remote = registry["cards"]
        self.assertEqual((first["runtimeId"], second["runtimeId"]), (f"llama.cpp-{OLD}-cuda",) * 2)
        self.assertEqual(first["localMetadata"]["omlxVersion"], first["runtimeId"])  # no spurious retest
        self.assertNotIn("runtimeId", remote)

    def test_reprepare_keeps_a_retained_version_and_moves_an_unobtainable_one(self):
        card = self.card(f"llama.cpp-{OLD}-cuda")
        self.assertEqual(jobs._windows_runtime_id(card, card["runtimeId"]), f"llama.cpp-{OLD}-cuda")
        self.assertEqual(jobs._windows_runtime_id(card, "llama.cpp-b1-cuda"), f"llama.cpp-{self.current}-cuda")

    def test_new_install_removes_only_versions_no_card_uses(self):
        old, cpu_old, new = install(self.root, OLD, "cuda"), install(self.root, OLD, "cpu"), install(self.root, self.current, "cuda")
        self.card(f"llama.cpp-{OLD}-cuda")
        runtime._remove_unused_versions(self.current)
        self.assertTrue(old.is_dir() and cpu_old.is_dir() and new.is_dir())
        self.cards.clear()
        self.card(f"llama.cpp-{self.current}-cuda")
        with patch.object(local_llm_runtime, "local_llm_status", return_value={"runtimeId": f"llama.cpp-{OLD}-cpu"}):
            runtime._remove_unused_versions(self.current)  # a running server keeps its folder
        self.assertTrue(cpu_old.is_dir())
        runtime._remove_unused_versions(self.current)
        self.assertFalse(old.exists() or cpu_old.exists())
        self.assertTrue(new.is_dir())
        self.assertEqual(sorted(path.name for path in old.parent.iterdir()), [f"{self.current}-cuda"])


if __name__ == "__main__":
    unittest.main()
