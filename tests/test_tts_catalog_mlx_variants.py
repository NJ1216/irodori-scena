import scena_test_isolation  # noqa: F401
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from server import app as _app  # noqa: F401
from server.modules import tts_downloads
from server.modules.tts_catalog import tts_catalog


EXPECTED_MLX_REPOS = {
    "Aratako/Irodori-TTS-v4.1-Small": (
        "mlx-community/Irodori-TTS-v4.1-Small-fp16",
        "mlx-community/Irodori-TTS-v4.1-Small-8bit",
    ),
    "Aratako/Irodori-TTS-v4.1-Small-MF": (
        "mlx-community/Irodori-TTS-v4.1-Small-MF-fp16",
        "mlx-community/Irodori-TTS-v4.1-Small-MF-8bit",
    ),
    "Aratako/Irodori-TTS-v4-Small": (
        "mlx-community/Irodori-TTS-v4-Small-fp16",
        "mlx-community/Irodori-TTS-v4-Small-8bit",
    ),
    "Aratako/Irodori-TTS-600M-v3-VoiceDesign": (
        "mlx-community/Irodori-TTS-600M-v3-VoiceDesign-fp16",
        "mlx-community/Irodori-TTS-600M-v3-VoiceDesign-8bit",
    ),
    "Aratako/Irodori-TTS-500M-v3": (
        "mlx-community/Irodori-TTS-500M-v3-fp16",
        "mlx-community/Irodori-TTS-500M-v3-8bit",
    ),
    "Aratako/Irodori-TTS-v5-Small": (
        "mlx-community/Irodori-TTS-v5-Small-fp16",
        "mlx-community/Irodori-TTS-v5-Small-8bit",
    ),
}


class TtsCatalogMlxVariantTests(unittest.TestCase):
    def setUp(self) -> None:
        self.models = {model["repo"]: model for model in tts_catalog()["models"]}

    def test_official_models_expose_pinned_mlx_variants(self) -> None:
        for base_repo, expected_repos in EXPECTED_MLX_REPOS.items():
            variants = [variant for variant in self.models[base_repo]["variants"] if not variant.get("derivedLocal") and (variant["backend"] == "mlx" or variant["id"] == "pytorch-fp32")]
            self.assertEqual([variant["id"] for variant in variants], ["pytorch-fp32", "mlx-fp16", "mlx-8bit"])
            self.assertEqual(tuple(variant["repo"] for variant in variants[1:]), expected_repos)
            for variant in variants[1:]:
                self.assertEqual(len(variant["revision"]), 40)
                self.assertEqual(variant["runtimePackage"], "mlx-audio==0.6.13" if "v5" in base_repo else "mlx-audio==0.5.0")
                self.assertFalse(variant["loraSupported"] and "v5" in base_repo)
                self.assertEqual(variant["supportedOs"], ["macos"])
                self.assertEqual(variant["supportedCpu"], ["arm64"])
                self.assertEqual(set(variant["downloadFiles"]), {entry["path"] for entry in variant["artifactFiles"]})
                model_hash = next(entry["sha256"] for entry in variant["artifactFiles"] if entry["path"] == "model.safetensors")
                self.assertEqual(model_hash, variant["modelSha256"])

    def test_v5_recommends_fp16_and_installs_it_in_its_own_python_312_environment(self) -> None:
        with patch("server.modules.tts_catalog.sys.platform", "darwin"), patch("server.modules.tts_catalog.platform.machine", return_value="arm64"):
            v5 = next(model for model in tts_catalog()["models"] if model["repo"] == "Aratako/Irodori-TTS-v5-Small")
        available = [variant for variant in v5["variants"] if variant["available"] and variant["backend"] in {"mlx", "pytorch"} and "macos" in variant["supportedOs"]]
        recommended = min(available, key=lambda variant: variant["recommendedOrder"])
        self.assertEqual(recommended["id"], "mlx-fp16")
        commands: list[list[str]] = []

        def run(command, **_options):
            commands.append(command)
            if command[1] == "venv":
                python = Path(command[-1]) / "bin/python"
                python.parent.mkdir(parents=True)
                python.touch()

        with tempfile.TemporaryDirectory() as temporary, patch.object(tts_downloads, "deps", SimpleNamespace(
            TTS_ENVIRONMENTS_ROOT=Path(temporary) / "environments", TTS_DOWNLOADS_ROOT=Path(temporary) / "downloads",
        )), patch.object(tts_downloads, "_uv_binary", return_value="uv"), patch.object(tts_downloads, "run_environment_command", side_effect=run), patch.object(
            tts_downloads, "environment_python", side_effect=lambda environment: environment / "bin/python"
        ):
            (Path(temporary) / "environments").mkdir()
            python = tts_downloads._ensure_mlx_environment({}, threading.Event(), recommended)
        self.assertEqual(python.parents[1].name, "mlx-audio-0.6.13")
        self.assertEqual(commands[0][:4], ["uv", "venv", "--python", "3.12"])
        self.assertIn("mlx-audio==0.6.13", commands[1])

    def test_v3_variants_follow_their_tokenizer_free_distribution(self) -> None:
        for base_repo in ("Aratako/Irodori-TTS-600M-v3-VoiceDesign", "Aratako/Irodori-TTS-500M-v3"):
            for variant in self.models[base_repo]["variants"][1:]:
                self.assertFalse(any(path.startswith("tokenizer/") for path in variant["downloadFiles"]))

    def test_anime_model_has_no_mlx_variants(self) -> None:
        anime = self.models["phasefield-audio/Irodori-TTS-v4.1-Anime"]

        self.assertEqual(
            [(variant["id"], variant["precision"], variant["backend"]) for variant in anime["variants"] if variant.get("visible", True)],
            [("pytorch-fp32", "FP32", "pytorch")],
        )
