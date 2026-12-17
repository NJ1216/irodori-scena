import scena_test_isolation  # noqa: F401
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from server import app as _app_module  # noqa: F401
from server.modules import tts_downloads


class WindowsEngineInstallTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.registry = {"engines": [], "models": [], "libraries": [],
                         "defaultEngineId": None, "defaultModelId": None}
        self.deps = SimpleNamespace(
            TTS_DOWNLOADS_ROOT=self.root / "downloads",
            TTS_ENGINES_ROOT=self.root / "engines",
            TTS_ENVIRONMENTS_ROOT=self.root / "environments",
            read_tts_registry=lambda: {key: list(value) if isinstance(value, list) else value
                                       for key, value in self.registry.items()},
            write_tts_registry=self._write_registry,
        )
        self.item = {
            "id": "engine", "displayName": "Irodori", "repo": "Aratako/Irodori-TTS",
            "commit": "commit", "pythonVersion": "3.10", "archiveUrl": "https://invalid.test/archive",
            "archiveSha256": "archive-sha", "dependencyLockSha256": "lock-sha",
            "optimizationProfile": "mps-fp32-v1", "license": "MIT", "licenseUrl": "https://invalid.test/license",
        }

    def _write_registry(self, registry):
        self.registry = registry

    @staticmethod
    def _download(_url, destination, _state, _cancel):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"archive")

    @staticmethod
    def _extract(_archive, destination):
        source = destination / "engine"
        source.mkdir(parents=True)
        (source / "infer.py").write_text("inference", encoding="utf-8")
        (source / "uv.lock").write_text("lock", encoding="utf-8")
        return source

    @staticmethod
    def _run(command, **_kwargs):
        if command[1] == "venv":
            environment = Path(command[-1])
            (environment / "Scripts").mkdir(parents=True)
            (environment / "Scripts/python.exe").write_text("python", encoding="utf-8")

    def _patch_install(self):
        return (
            patch.object(tts_downloads, "deps", self.deps),
            patch.object(tts_downloads, "is_windows", return_value=True),
            patch.object(tts_downloads, "download_url", side_effect=self._download),
            patch.object(tts_downloads, "safe_extract", side_effect=self._extract),
            patch.object(tts_downloads, "_sha256", side_effect=lambda path: "archive-sha" if path.name == "engine.tar.gz" else "lock-sha"),
            patch.object(tts_downloads, "_uv_binary", return_value="uv"),
            patch.object(tts_downloads, "run_environment_command", side_effect=self._run),
            patch.object(tts_downloads, "inference_install_options", return_value=(["--extra", "cu128"], "cuda-fp32-v1")),
            patch.object(tts_downloads.shutil, "disk_usage", return_value=SimpleNamespace(free=20 * 1024**3)),
            patch("server.modules.tts_install_placement.environment_python", side_effect=lambda path: path / "Scripts/python.exe"),
            patch.object(tts_downloads, "environment_python", side_effect=lambda path: path / "Scripts/python.exe"),
            patch.object(tts_downloads, "engine_environment_path", side_effect=lambda _staging, target: target),
        )

    def _install(self):
        patches = self._patch_install()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7], patches[8], patches[9], patches[10], patches[11]:
            tts_downloads._install_engine(self.item, {}, threading.Event())

    def test_registry_failure_rolls_back_promoted_engine_and_final_environment(self):
        self.deps.write_tts_registry = lambda _registry: (_ for _ in ()).throw(OSError("registry failed"))

        with self.assertRaisesRegex(OSError, "registry failed"):
            self._install()

        self.assertFalse((self.root / "engines/commit").exists())
        self.assertFalse((self.root / "environments/commit").exists())
        self.assertEqual(self.registry["engines"], [])

    def test_retry_recovers_unregistered_partial_paths_then_persists_resolvable_runtime(self):
        for path in (self.root / "engines/commit", self.root / "environments/commit"):
            path.mkdir(parents=True)
            (path / "partial").write_text("stale", encoding="utf-8")

        self._install()

        card = self.registry["engines"][0]
        self.assertEqual(card["optimizationProfile"], "cuda-fp32-v1")
        self.assertEqual(Path(card["path"]), self.root / "engines/commit")
        self.assertEqual(Path(card["pythonPath"]), self.root / "environments/commit/Scripts/python.exe")
        self.assertTrue(Path(card["path"], "infer.py").is_file())
        self.assertTrue(Path(card["pythonPath"]).is_file())

    def test_posix_retry_clears_leftover_staged_environment_only_inside_downloads(self):
        staged = self.root / "downloads/engine-commit/environment"
        staged.mkdir(parents=True)
        (staged / "pyvenv.cfg").write_text("stale", encoding="utf-8")
        (self.root / "engines").mkdir()
        (self.root / "environments").mkdir()
        commands = []

        def run(command, **_kwargs):
            commands.append(command)
            if command[1] == "venv":
                self.assertIn("--clear", command)
                target = Path(command[-1])
                self.assertEqual(target, staged)
                self.assertTrue(target.is_relative_to(self.deps.TTS_DOWNLOADS_ROOT))
                (target / "bin").mkdir(parents=True, exist_ok=True)
                (target / "bin/python").write_text("python", encoding="utf-8")

        patches = self._patch_install()
        with patches[0], patches[2], patches[3], patches[4], patches[5], patches[7], patches[8], \
                patch.object(tts_downloads, "is_windows", return_value=False), \
                patch.object(tts_downloads, "engine_environment_path", side_effect=lambda staging, _target: staging), \
                patch.object(tts_downloads, "environment_python", side_effect=lambda path: path / "bin/python"), \
                patch("server.modules.tts_install_placement.environment_python", side_effect=lambda path: path / "bin/python"), \
                patch.object(tts_downloads, "run_environment_command", side_effect=run):
            tts_downloads._install_engine(self.item, {}, threading.Event())

        self.assertEqual([command[1] for command in commands], ["venv", "sync"])
        self.assertTrue((self.root / "environments/commit/bin/python").is_file())
        self.assertEqual(self.registry["engines"][0]["id"], "engine")

    def _posix_install(self, item):
        commands, requirements = [], []
        (self.root / "engines").mkdir(exist_ok=True)
        (self.root / "environments").mkdir(exist_ok=True)
        staged = self.root / "downloads/engine-commit/environment"

        def run(command, **_kwargs):
            commands.append(command)
            if command[1] == "venv":
                (staged / "bin").mkdir(parents=True, exist_ok=True)
                (staged / "bin/python").write_text("python", encoding="utf-8")
            if command[1:3] == ["pip", "install"]:
                requirements.append(Path(command[-1]).read_text(encoding="utf-8"))
                if self.fail_pip:
                    raise OSError("pip failed")

        patches = self._patch_install()
        with patches[0], patches[2], patches[3], patches[4], patches[5], patches[7], patches[8], \
                patch.object(tts_downloads, "is_windows", return_value=False), \
                patch.object(tts_downloads, "engine_environment_path", side_effect=lambda staging, _target: staging), \
                patch.object(tts_downloads, "environment_python", side_effect=lambda path: path / "bin/python"), \
                patch("server.modules.tts_install_placement.environment_python", side_effect=lambda path: path / "bin/python"), \
                patch.object(tts_downloads, "run_environment_command", side_effect=run):
            tts_downloads._install_engine(item, {}, threading.Event())
        return commands, requirements

    fail_pip = False

    def test_engine_without_wheel_overrides_keeps_its_exact_commands(self):
        commands, _ = self._posix_install(self.item)

        self.assertEqual(commands[1], ["uv", "sync", "--frozen", "--no-dev", "--extra", "cu128", "--project",
                                       str(self.root / "downloads/engine-commit/source/engine")])

    def test_engine_with_wheel_overrides_installs_hash_pinned_binary_wheels_after_the_sync(self):
        from server.modules import tts_catalog
        item = {**self.item, "wheelOverrides": tts_catalog.V5_WHEEL_OVERRIDES}
        commands, requirements = self._posix_install(item)

        source = str(self.root / "downloads/engine-commit/source/engine")
        self.assertEqual([c[1] for c in commands], ["venv", "sync", "pip"])
        self.assertEqual(commands[1], ["uv", "sync", "--frozen", "--no-dev", "--extra", "cu128",
                                       "--no-install-package", "sentencepiece", "--project", source])
        staged_python = str(self.root / "downloads/engine-commit/environment/bin/python")
        self.assertEqual(commands[2][:9], ["uv", "pip", "install", "--python", staged_python, "--only-binary", ":all:", "--require-hashes", "-r"])
        self.assertEqual(Path(commands[2][-1]).parent, self.root / "downloads/engine-commit")
        self.assertTrue(requirements[0].startswith("sentencepiece==0.2.3"))
        for digest in tts_catalog.V5_WHEEL_OVERRIDES[0]["sha256"]:
            self.assertIn(f"--hash=sha256:{digest}", requirements[0])
        self.assertEqual(self.registry["engines"][0]["id"], "engine")

    def test_failed_wheel_install_publishes_nothing_and_the_retry_succeeds(self):
        from server.modules import tts_catalog
        item = {**self.item, "wheelOverrides": tts_catalog.V5_WHEEL_OVERRIDES}
        self.fail_pip = True
        with self.assertRaisesRegex(OSError, "pip failed"):
            self._posix_install(item)
        self.assertEqual(self.registry["engines"], [])
        self.assertFalse((self.root / "engines/commit").exists())

        self.fail_pip = False
        commands, _ = self._posix_install(item)
        self.assertEqual([c[1] for c in commands], ["venv", "sync", "pip"])
        self.assertIn("--clear", commands[0])
        self.assertEqual(self.registry["engines"][0]["id"], "engine")

    def test_cancelling_environment_construction_never_publishes_the_engine(self):
        cancel = threading.Event()
        calls = []

        def run(command, **options):
            self.assertIs(options["cancel"], cancel)
            calls.append(command[1])
            self._run(command)
            if command[1] == "sync":
                cancel.set()
                raise InterruptedError

        patches = self._patch_install()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[7], patches[8], patches[9], patches[10], patches[11], \
                patch.object(tts_downloads, "run_environment_command", side_effect=run):
            with self.assertRaises(InterruptedError):
                tts_downloads._install_engine(self.item, {}, cancel)
        self.assertEqual(calls, ["venv", "sync"])
        self.assertEqual(self.registry["engines"], [])
        self.assertFalse((self.root / "engines/commit").exists())

    def test_environment_stage_records_its_start_and_reads_uv_downloads(self):
        state = {}
        outputs = []

        def run(command, **options):
            outputs.append(options.get("on_output"))
            self._run(command)
            if command[1] == "sync":
                self.assertEqual(state["stage"], "environment")
                self.assertIsInstance(state["stageStartedAt"], int)
                options["on_output"]("Downloading torch (2.0GiB)\n Downloaded torch\n")

        patches = self._patch_install()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[7], patches[8], patches[9], patches[10], patches[11], \
                patch.object(tts_downloads, "run_environment_command", side_effect=run):
            tts_downloads._install_engine(self.item, state, threading.Event())
        self.assertTrue(outputs and all(callable(output) for output in outputs))
        self.assertEqual(state["environmentDownload"]["doneBytes"], 2 * 1024**3)


if __name__ == "__main__":
    unittest.main()
