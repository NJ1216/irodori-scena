from __future__ import annotations

import scena_test_isolation  # noqa: F401
import hashlib
import re
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from server import app as _app  # noqa: F401
from server.modules import inference, runtime_state, tts_downloads, tts_watermark
from server.modules.tts_watermark import INTEGRITY_ERROR, WATERMARK_FILES, WATERMARK_MODEL_DIR, WATERMARK_REVISION, ensure_watermark, watermark_complete, watermark_model_dir

CONTENT = {name: name.encode() * 3 for name, _, _ in WATERMARK_FILES}
FAKE_FILES = tuple((name, len(data), hashlib.sha256(data).hexdigest()) for name, data in CONTENT.items())


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _worker_environment(engine: Path, runtime: dict) -> dict:
    """Start the worker with the real watermark step (the shared helper in other tests stubs it out)."""
    with patch.object(runtime_state, "INFERENCE_WORKER", None), patch(
        "server.modules.tts_registry.selected_tts_runtime", return_value=runtime
    ), patch.object(inference.subprocess, "Popen") as popen:
        inference.inference_worker_locked(engine)
    return popen.call_args.kwargs["env"]


class Downloader:
    def __init__(self, *, corrupt: str | None = None, error: Exception | None = None) -> None:
        self.calls: list[tuple[str, str, list[str]]] = []
        self.corrupt, self.error = corrupt, error

    def __call__(self, repo, revision, target, state, cancel, files):
        self.calls.append((repo, revision, list(files)))
        if self.error:
            raise self.error
        for name in files:
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"corrupted!" if name == self.corrupt else CONTENT[name])


class PinnedAssetTests(unittest.TestCase):
    def test_pins_the_reviewed_revision_and_only_the_files_the_44khz_model_loads(self) -> None:
        self.assertEqual(tts_watermark.WATERMARK_REPO, "sony/silentcipher")
        self.assertRegex(WATERMARK_REVISION, r"^[0-9a-f]{40}$")
        names = {name for name, _, _ in WATERMARK_FILES}
        self.assertEqual(names, {f"{WATERMARK_MODEL_DIR}/{leaf}" for leaf in ("enc_c.ckpt", "dec_c.ckpt", "dec_m_0.ckpt", "hparams.yaml")})
        for _, size, digest in WATERMARK_FILES:
            self.assertGreater(size, 0)
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_release_inventory_derives_the_download_from_these_constants(self) -> None:
        from tools.release.runtime_inventory import runtime_entries

        root = Path(__file__).resolve().parents[1]
        ids = {entry["id"] for entry, _ in runtime_entries(root)}
        self.assertIn(f"download:{tts_watermark.WATERMARK_REPO}@{WATERMARK_REVISION}", ids)


class EnsureWatermarkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "watermarks"
        self.downloads = Path(self.temporary.name) / "downloads"
        patcher = patch.object(tts_watermark, "WATERMARK_FILES", FAKE_FILES)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.temporary.cleanup)

    def ensure(self, downloader: Downloader) -> Path:
        return ensure_watermark(self.root, self.downloads, downloader, _sha, {"totalBytes": 0, "downloadedBytes": 0}, threading.Event())

    def test_missing_files_are_downloaded_from_the_pinned_revision_verified_and_published(self) -> None:
        downloader = Downloader()
        directory = self.ensure(downloader)
        self.assertEqual(downloader.calls, [("sony/silentcipher", WATERMARK_REVISION, [name for name, _, _ in FAKE_FILES])])
        self.assertEqual(directory, watermark_model_dir(self.root))
        self.assertTrue(watermark_complete(self.root))
        self.assertTrue((directory / "hparams.yaml").is_file())
        self.assertFalse((self.downloads / f"watermark-{WATERMARK_REVISION}").exists())

    def test_a_complete_install_never_touches_the_network(self) -> None:
        self.ensure(Downloader())
        again = Downloader(error=AssertionError("no download expected"))
        self.assertEqual(self.ensure(again), watermark_model_dir(self.root))
        self.assertEqual(again.calls, [])

    def test_an_existing_install_missing_only_one_file_is_completed(self) -> None:
        directory = self.ensure(Downloader())
        (directory / "dec_m_0.ckpt").unlink()
        self.assertFalse(watermark_complete(self.root))
        downloader = Downloader()
        self.ensure(downloader)
        self.assertEqual(len(downloader.calls), 1)
        self.assertTrue(watermark_complete(self.root))

    def test_a_wrong_size_file_makes_the_asset_incomplete(self) -> None:
        directory = self.ensure(Downloader())
        (directory / "enc_c.ckpt").write_bytes(b"truncated")
        self.assertFalse(watermark_complete(self.root))

    def test_a_hash_mismatch_discards_the_file_and_publishes_nothing(self) -> None:
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.ensure(Downloader(corrupt=FAKE_FILES[1][0]))
        self.assertEqual(INTEGRITY_ERROR, "モデルまたはCodecのSHA-256が一致しません。")
        self.assertFalse((self.root / WATERMARK_REVISION).exists())
        self.assertFalse((self.downloads / f"watermark-{WATERMARK_REVISION}" / FAKE_FILES[1][0]).exists())

    def test_a_failed_download_publishes_nothing_and_the_next_attempt_retries(self) -> None:
        with self.assertRaises(OSError):
            self.ensure(Downloader(error=OSError("offline")))
        self.assertFalse(watermark_complete(self.root))
        self.ensure(Downloader())
        self.assertTrue(watermark_complete(self.root))


class HuggingFaceCacheTests(unittest.TestCase):
    """Files upstream already fetched into the user's Hugging Face cache are copied, never moved, and verified like a download."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        self.root, self.downloads, self.hub = base / "watermarks", base / "downloads", base / "hub"
        self.snapshot = self.hub / "models--sony--silentcipher" / "snapshots" / WATERMARK_REVISION
        self.blobs = self.hub / "models--sony--silentcipher" / "blobs"
        patcher = patch.object(tts_watermark, "WATERMARK_FILES", FAKE_FILES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def cache(self, *, corrupt: str | None = None, only: int | None = None) -> None:
        self.blobs.mkdir(parents=True)
        for index, (name, _, _) in enumerate(FAKE_FILES):
            if only is not None and index >= only:
                break
            blob = self.blobs / f"blob{index}"
            blob.write_bytes(b"X" * len(CONTENT[name]) if name == corrupt else CONTENT[name])
            link = self.snapshot / name
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(blob)

    def ensure(self, downloader: Downloader) -> Path:
        return ensure_watermark(self.root, self.downloads, downloader, _sha, {"totalBytes": 0, "downloadedBytes": 0}, threading.Event(), self.hub)

    def test_matching_cached_files_are_copied_as_regular_files_without_any_download(self) -> None:
        self.cache()
        downloader = Downloader(error=AssertionError("network used"))
        directory = self.ensure(downloader)
        self.assertEqual(downloader.calls, [])
        self.assertTrue(watermark_complete(self.root))
        self.assertFalse((directory / "hparams.yaml").is_symlink())
        self.assertTrue((self.snapshot / FAKE_FILES[0][0]).is_symlink())  # the cache is untouched
        self.assertEqual(len(list(self.blobs.iterdir())), len(FAKE_FILES))

    def test_a_mismatching_cached_file_is_discarded_and_only_it_is_downloaded(self) -> None:
        bad = FAKE_FILES[1][0]
        self.cache(corrupt=bad)
        downloader = Downloader()
        self.ensure(downloader)
        self.assertEqual(downloader.calls, [("sony/silentcipher", WATERMARK_REVISION, [bad])])
        self.assertEqual((watermark_model_dir(self.root).parent.parent / bad).read_bytes(), CONTENT[bad])
        self.assertEqual((self.blobs / "blob1").read_bytes(), b"X" * len(CONTENT[bad]))  # cache not repaired or modified

    def test_a_partial_cache_downloads_the_rest(self) -> None:
        self.cache(only=2)
        downloader = Downloader()
        self.ensure(downloader)
        self.assertEqual(downloader.calls[0][2], [name for name, _, _ in FAKE_FILES[2:]])

    def test_without_a_cache_everything_is_downloaded(self) -> None:
        downloader = Downloader()
        self.ensure(downloader)
        self.assertEqual(downloader.calls[0][2], [name for name, _, _ in FAKE_FILES])

    def test_the_hub_directory_follows_the_huggingface_environment(self) -> None:
        with patch.dict(tts_watermark.os.environ, {"HF_HUB_CACHE": "/x/hub"}):
            self.assertEqual(tts_watermark.huggingface_hub_dir(), Path("/x/hub"))
        with patch.dict(tts_watermark.os.environ, {"HF_HOME": "/y"}, clear=False):
            tts_watermark.os.environ.pop("HF_HUB_CACHE", None)
            self.assertEqual(tts_watermark.huggingface_hub_dir(), Path("/y/hub"))


class InstallAndWorkerIntegrationTests(unittest.TestCase):
    def test_the_install_job_ensures_the_watermark_for_pytorch_models_only(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch.object(tts_downloads, "deps", SimpleNamespace(
            TTS_WATERMARKS_ROOT=Path(temporary) / "wm", TTS_DOWNLOADS_ROOT=Path(temporary) / "dl")), \
                patch.object(tts_downloads, "_download_hf_repo", Downloader()) as downloader, \
                patch.object(tts_watermark, "WATERMARK_FILES", FAKE_FILES), patch.object(tts_downloads, "_sha256", _sha), \
                patch.object(tts_downloads, "huggingface_hub_dir", return_value=Path(temporary) / "no-hub"):
            state = {"totalBytes": 0, "downloadedBytes": 0}
            path = tts_downloads.ensure_watermark_assets(state, threading.Event())
            self.assertTrue((path / "hparams.yaml").is_file())
            self.assertEqual(len(downloader.calls), 1)

    def test_worker_environment_carries_the_managed_directory_and_no_hub_access_is_needed(self) -> None:
        from test_tts_quantized_worker import _pytorch_runtime

        with tempfile.TemporaryDirectory() as temporary:
            engine, _, runtime = _pytorch_runtime(Path(temporary))
            managed = Path(temporary) / "wm"
            with patch.object(tts_downloads, "ensure_watermark_assets", return_value=managed):
                environment = _worker_environment(engine, runtime)
            self.assertEqual(environment["IRODORI_TTS_WATERMARK_DIR"], str(managed))

    def test_missing_watermark_files_leave_the_runtime_incomplete_instead_of_unmarked(self) -> None:
        from test_tts_quantized_worker import _pytorch_runtime

        with tempfile.TemporaryDirectory() as temporary:
            engine, _, runtime = _pytorch_runtime(Path(temporary))
            for failure in (OSError("offline"), ValueError(INTEGRITY_ERROR)):
                with self.subTest(failure=type(failure).__name__), \
                        patch.object(tts_downloads, "ensure_watermark_assets", side_effect=failure), \
                        patch.object(inference.subprocess, "Popen") as popen:
                    with self.assertRaises(HTTPException) as caught:
                        _worker_environment(engine, runtime)
                    self.assertEqual(caught.exception.status_code, 409)
                    popen.assert_not_called()

    def test_mlx_workers_do_not_use_the_watermark_directory(self) -> None:
        source = Path(inference.__file__).read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"IRODORI_TTS_WATERMARK_DIR", source)), 1)
        self.assertRegex(source, r"(?s)if not mlx:\n(?:(?!\n    [a-z]).)*IRODORI_TTS_WATERMARK_DIR")


class LifecycleTests(unittest.TestCase):
    def test_verification_requires_the_watermark_files_for_pytorch_variants_only(self) -> None:
        from server.modules import tts_asset_lifecycle as lifecycle

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "model").mkdir()
            (root / "model" / "model.safetensors").write_bytes(b"m")
            (root / "codec").mkdir()
            (root / "codec" / "weights.pth").write_bytes(b"c")
            (root / "codec" / "model.safetensors").write_bytes(b"c")
            card = {"path": str(root / "model"), "codecPath": str(root / "codec")}
            with patch.object(lifecycle, "deps", SimpleNamespace(TTS_WATERMARKS_ROOT=root / "wm")), \
                    patch.object(tts_watermark, "WATERMARK_FILES", FAKE_FILES), patch.object(lifecycle, "watermark_complete", tts_watermark.watermark_complete):
                self.assertFalse(lifecycle._variant_files_present(card, {"backend": "pytorch"}))
                self.assertTrue(lifecycle._variant_files_present(card, {"backend": "mlx"}))
                ensure_watermark(root / "wm", root / "dl", Downloader(), _sha, {"totalBytes": 0, "downloadedBytes": 0}, threading.Event())
                self.assertTrue(lifecycle._variant_files_present(card, {"backend": "pytorch"}))


if __name__ == "__main__":
    unittest.main()
