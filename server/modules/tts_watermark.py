"""The SilentCipher watermark model: a pinned, SCENA-managed asset of every PyTorch Irodori engine.

Upstream's `silentcipher.get_model` would otherwise download the repository's current revision from the Hub on every
worker start (and silently skip the watermark offline). SCENA fetches exactly the files the 44.1 kHz model loads once,
verifies size and SHA-256, stores them next to the Codec, and hands the directory to the worker explicitly.
Pure file logic only: the downloader and hash function are injected so this module has no application imports.
"""
from __future__ import annotations

import os
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

WATERMARK_REPO = "sony/silentcipher"
WATERMARK_REVISION = "a1c4d021905e0dc5b24be5f68db5fc4dba410ee1"
WATERMARK_MODEL_DIR = "44_1_khz/73999_iteration"
# (path in the repository, size in bytes, SHA-256). `get_model` reads enc_c, dec_c, dec_m_0 (n_messages 1) and hparams.yaml;
# opt.ckpt in the same folder is optimizer state for training and is not downloaded.
WATERMARK_FILES: tuple[tuple[str, int, str], ...] = (
    (f"{WATERMARK_MODEL_DIR}/enc_c.ckpt", 184765, "ff64f80d2391fdfc888e4103c499be4a2c958e59626587a1eab6db93204814c7"),
    (f"{WATERMARK_MODEL_DIR}/dec_c.ckpt", 2008794, "c23b57635172b2fbd3a8531d15ba76b5885a10d0fe902ccb823c521c56041b33"),
    (f"{WATERMARK_MODEL_DIR}/dec_m_0.ckpt", 9554818, "829540c058270d29788f05294894d45bf436e44add0e1099422242ebb94b7088"),
    (f"{WATERMARK_MODEL_DIR}/hparams.yaml", 1474, "27735fd4db0c00c29fef7af872ad1e5efe854e48d530a86c75beac2b87f09ce3"),
)
INTEGRITY_ERROR = "モデルまたはCodecのSHA-256が一致しません。"
_LOCK = threading.Lock()


def watermark_model_dir(root: Path) -> Path:
    """Directory handed to the worker (`IRODORI_TTS_WATERMARK_DIR`); it holds the checkpoints and hparams.yaml."""
    return root / WATERMARK_REVISION / WATERMARK_MODEL_DIR


def watermark_complete(root: Path) -> bool:
    """Cheap readiness check, like the Codec's: every file exists with its pinned size (the hash is checked on install)."""
    base = root / WATERMARK_REVISION
    return all((base / name).is_file() and (base / name).stat().st_size == size for name, size, _ in WATERMARK_FILES)


def huggingface_hub_dir() -> Path:
    """The user's Hugging Face hub cache, resolved as huggingface_hub does (HF_HUB_CACHE, HF_HOME, ~/.cache/huggingface)."""
    override = os.getenv("HF_HUB_CACHE")
    home = Path(os.getenv("HF_HOME", "~/.cache/huggingface")).expanduser()
    return Path(override).expanduser() if override else (home if home.name == "hub" else home / "hub")


def _seed_from_huggingface_cache(staging: Path, hub: Path, sha256: Callable[[Path], str]) -> None:
    """Copy pinned files already fetched by upstream into the staging folder; the cache itself is only read.

    Real file contents are copied (the cache holds symlinks to blobs); size and SHA-256 are checked afterwards like a download.
    """
    snapshot = hub / "models--sony--silentcipher" / "snapshots" / WATERMARK_REVISION
    for name, size, digest in WATERMARK_FILES:
        source, destination = snapshot / name, staging / name
        try:
            if destination.is_file() or not source.is_file() or source.stat().st_size != size:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)  # follows symlinks, writes a regular file
            if sha256(destination) != digest:
                destination.unlink()  # a mismatching cached file is discarded; the normal download follows
        except OSError:
            destination.unlink(missing_ok=True)


def ensure_watermark(
    root: Path,
    downloads_root: Path,
    download: Callable[[str, str, Path, dict[str, Any], threading.Event, list[str]], None],
    sha256: Callable[[Path], str],
    state: dict[str, Any],
    cancel: threading.Event,
    cache_hub: Path | None = None,
) -> Path:
    """Return the managed model directory, downloading and verifying the pinned files first when they are missing."""
    with _LOCK:
        if watermark_complete(root):
            return watermark_model_dir(root)
        staging = downloads_root / f"watermark-{WATERMARK_REVISION}"
        if cache_hub is not None:
            _seed_from_huggingface_cache(staging, cache_hub, sha256)
        missing = [name for name, size, _ in WATERMARK_FILES if not (staging / name).is_file() or (staging / name).stat().st_size != size]
        if missing:
            download(WATERMARK_REPO, WATERMARK_REVISION, staging, state, cancel, missing)
        state["stage"] = "verifying"
        for name, size, digest in WATERMARK_FILES:
            path = staging / name
            if not path.is_file() or path.stat().st_size != size or sha256(path) != digest:
                path.unlink(missing_ok=True)
                raise ValueError(INTEGRITY_ERROR)
        target = root / WATERMARK_REVISION
        root.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(target, ignore_errors=True)
        staging.replace(target)
        return watermark_model_dir(root)
