"""Make upstream's SilentCipher watermark load SCENA's managed, pinned files instead of the Hugging Face Hub.

The pinned engines call `silentcipher.get_model(model_type="44.1k", device=...)` with default paths, which do not exist,
so silentcipher would download the repository's current revision on every worker start (and upstream silently skips the
watermark when that fails). SCENA gives the worker the directory of its verified copy in `IRODORI_TTS_WATERMARK_DIR`;
this wrapper passes it as the explicit checkpoint and config paths. The same files are read, so the audio is unchanged,
and the upstream checkout is not modified.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

WATERMARK_DIR_ENV = "IRODORI_TTS_WATERMARK_DIR"
REQUIRED_FILES = ("enc_c.ckpt", "dec_c.ckpt", "dec_m_0.ckpt", "hparams.yaml")


def managed_watermark_dir(environ: Mapping[str, str] | None = None) -> Path:
    value = (os.environ if environ is None else environ).get(WATERMARK_DIR_ENV, "")
    if not value:
        raise RuntimeError("SCENA must provide the watermark model directory explicitly.")
    directory = Path(value)
    if not all((directory / name).is_file() for name in REQUIRED_FILES):
        raise FileNotFoundError("The selected local TTS runtime is incomplete.")
    return directory


def install_managed_watermark(module: Any = None, environ: Mapping[str, str] | None = None) -> bool:
    """Route `silentcipher.get_model` to the managed files; False when silentcipher is not installed (upstream then skips it)."""
    directory = managed_watermark_dir(environ)
    if module is None:
        try:
            import silentcipher as module
        except ImportError:
            return False
    original = module.get_model
    if getattr(original, "scena_managed", False):
        return True

    def get_model(model_type: str = "44.1k", ckpt_path: str | None = None, config_path: str | None = None, device: str = "cpu") -> Any:
        if model_type != "44.1k":
            raise ValueError("SCENA manages only the 44.1 kHz SilentCipher model.")
        return original(model_type=model_type, ckpt_path=str(directory), config_path=str(directory / "hparams.yaml"), device=device)

    get_model.scena_managed = True  # type: ignore[attr-defined]
    module.get_model = get_model
    return True
