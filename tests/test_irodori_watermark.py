from __future__ import annotations

import scena_test_isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from server.irodori_watermark import REQUIRED_FILES, WATERMARK_DIR_ENV, install_managed_watermark, managed_watermark_dir


def _directory(root: Path, names=REQUIRED_FILES) -> Path:
    for name in names:
        (root / name).write_bytes(b"x")
    return root


class ManagedWatermarkWorkerTests(unittest.TestCase):
    def test_upstream_default_call_loads_the_managed_files_without_the_hub(self) -> None:
        calls = []
        module = SimpleNamespace(get_model=lambda **kwargs: calls.append(kwargs) or "model")
        with tempfile.TemporaryDirectory() as temporary:
            directory = _directory(Path(temporary))
            self.assertTrue(install_managed_watermark(module, {WATERMARK_DIR_ENV: str(directory)}))
            # How irodori_tts/watermark.py calls it: model type and device only.
            self.assertEqual(module.get_model(model_type="44.1k", device="mps"), "model")
        self.assertEqual(calls, [{"model_type": "44.1k", "ckpt_path": str(directory), "config_path": str(directory / "hparams.yaml"), "device": "mps"}])

    def test_installing_twice_does_not_stack_wrappers(self) -> None:
        calls = []
        module = SimpleNamespace(get_model=lambda **kwargs: calls.append(kwargs))
        with tempfile.TemporaryDirectory() as temporary:
            environment = {WATERMARK_DIR_ENV: str(_directory(Path(temporary)))}
            install_managed_watermark(module, environment)
            first = module.get_model
            install_managed_watermark(module, environment)
            self.assertIs(module.get_model, first)
            module.get_model(model_type="44.1k", device="cpu")
        self.assertEqual(len(calls), 1)

    def test_a_missing_variable_or_file_fails_instead_of_falling_back_to_the_hub(self) -> None:
        with self.assertRaises(RuntimeError):
            managed_watermark_dir({})
        with tempfile.TemporaryDirectory() as temporary:
            partial = _directory(Path(temporary), REQUIRED_FILES[:-1])
            with self.assertRaises(FileNotFoundError):
                managed_watermark_dir({WATERMARK_DIR_ENV: str(partial)})
            module = SimpleNamespace(get_model=lambda **_: "hub")
            with self.assertRaises(FileNotFoundError):
                install_managed_watermark(module, {WATERMARK_DIR_ENV: str(partial)})
            self.assertEqual(module.get_model(), "hub")

    def test_only_the_managed_44khz_model_is_available(self) -> None:
        module = SimpleNamespace(get_model=lambda **_: "model")
        with tempfile.TemporaryDirectory() as temporary:
            install_managed_watermark(module, {WATERMARK_DIR_ENV: str(_directory(Path(temporary)))})
            with self.assertRaises(ValueError):
                module.get_model(model_type="16k", device="cpu")

    def test_both_pytorch_workers_install_the_wrapper_before_loading_the_upstream_runtime(self) -> None:
        server = Path(__file__).resolve().parents[1] / "server"
        for name, anchor in (("irodori_worker.py", "get_load_adapted_runtime("), ("irodori_v5_worker.py", "InferenceRuntime.from_key(key)")):
            source = (server / name).read_text(encoding="utf-8")
            with self.subTest(worker=name):
                self.assertIn("install_managed_watermark()", source)
                self.assertLess(source.index("    install_managed_watermark()"), source.index(anchor))


if __name__ == "__main__":
    unittest.main()
