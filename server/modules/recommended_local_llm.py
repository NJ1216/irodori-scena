"""The one pinned built-in LLM recommended for this machine.

Authority: decisions/Recommended built-in LLM model.md. The rule reads installed
hardware totals, never current free memory, so the advice does not change with
what else happens to be running.
"""
from __future__ import annotations

import platform
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from server.registry import deps

GIB = 1024**3
LARGE = "26b-a4b"
SMALL = "e4b"


@dataclass(frozen=True)
class PinnedFile:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class RecommendedModel:
    tier: str
    platform: str
    repo_id: str
    revision: str
    display_name: str
    variant: str | None
    files: tuple[PinnedFile, ...]
    download_bytes: int


# Pins were read from the Hugging Face API on 2026-12-11 (metadata only). Every
# entry is Apache-2.0 on its model card. All entries are unsloth builds (owner
# decision 2026-12-11): UD MLX on Mac (mixed 4-8 bits per layer), GGUF on Windows
# with the quantization chosen in decisions/Recommended built-in LLM model.md.
CATALOG: tuple[RecommendedModel, ...] = (
    RecommendedModel(
        LARGE, "win32", "unsloth/gemma-4-26B-A4B-it-GGUF", "c099eb48e663fd284577b04978a94ffccb261841",
        "Gemma 4 26B-A4B", "gemma-4-26B-A4B-it-UD-IQ4_NL",
        (PinnedFile("gemma-4-26B-A4B-it-UD-IQ4_NL.gguf", 13613037280,
                    "eeb867f279ea5a3d52a0dc15fe8ada677b3328a328530957f3f9a5da93cb10b8"),),
        13613037280,
    ),
    RecommendedModel(
        SMALL, "win32", "unsloth/gemma-4-E4B-it-GGUF", "bfc15c382204943c3a8fff0c750b94ae2364d7a3",
        "Gemma 4 E4B", "gemma-4-E4B-it-UD-Q4_K_XL",
        (PinnedFile("gemma-4-E4B-it-UD-Q4_K_XL.gguf", 5126306944,
                    "3cf61de12daa015ee0f7b68e7b7c541405bf220e1e942bad8b47cab827d7df80"),),
        5126306944,
    ),
    RecommendedModel(
        LARGE, "darwin", "unsloth/gemma-4-26b-a4b-it-UD-MLX-4bit", "ea6005b2a9b3dda91bcb26cb94a6ddf3a2eea4df",
        "Gemma 4 26B-A4B", None,
        (
            PinnedFile("model-00001-of-00004.safetensors", 5366540388,
                       "b6b1e51cc68fc380960773cf2aa750cafeee11e4f55e1f3e5be96b03af6bf67d"),
            PinnedFile("model-00002-of-00004.safetensors", 5320276770,
                       "dccab47ddf43419ce66dc4de29771561bcd957911f617ac17e452ffd79d43e4a"),
            PinnedFile("model-00003-of-00004.safetensors", 5361020675,
                       "74c2d3332855a7b5157a09f0c67af87b7410ad9173f1416cda9e832238a8698a"),
            PinnedFile("model-00004-of-00004.safetensors", 56796540,
                       "aef7fad27fdb4096651a527676377d8d87ea3a371e2cbf296da00d0b29abd8a5"),
            PinnedFile("tokenizer.json", 32169626,
                       "cc8d3a0ce36466ccc1278bf987df5f71db1719b9ca6b4118264f45cb627bfe0f"),
        ),
        # Every file of the revision, as the MLX download fetches them all.
        16137119602,
    ),
    RecommendedModel(
        SMALL, "darwin", "unsloth/gemma-4-E4B-it-UD-MLX-4bit", "549bd405037d98ba91de026f851569932fd73d3b",
        "Gemma 4 E4B", None,
        (
            PinnedFile("model-00001-of-00002.safetensors", 3273206126,
                       "453cc0af7cd9a3bcaebea78432884d8fd738d5b263c3ce72bb5f50ab5e78ba55"),
            PinnedFile("model-00002-of-00002.safetensors", 3301494681,
                       "2d17a861a6f19da2bd201b33b19e909a28f5b09c1512b7dc3ee7905bc008b084"),
            PinnedFile("tokenizer.json", 32169626,
                       "cc8d3a0ce36466ccc1278bf987df5f71db1719b9ca6b4118264f45cb627bfe0f"),
        ),
        # Every file of the revision, as the MLX download fetches them all.
        6607317601,
    ),
)


def recommended_tier(os_name: str, *, ram_gb: int | None, nvidia_vram_gb: int | None = None,
                     apple_silicon: bool = True) -> str | None:
    """Apply the approved rule to whole-GB installed totals; unknown hardware gets no model."""
    if ram_gb is None:
        return None
    if os_name == "win32":
        if nvidia_vram_gb is not None and nvidia_vram_gb >= 6 and ram_gb >= 16:
            return LARGE
        return SMALL if ram_gb >= 8 else None
    if os_name == "darwin" and apple_silicon:
        if ram_gb >= 36:
            return LARGE
        return SMALL if ram_gb >= 16 else None
    return None


def catalog_entry(os_name: str, tier: str | None) -> RecommendedModel | None:
    return next((item for item in CATALOG if item.platform == os_name and item.tier == tier), None)


def pinned_revisions() -> dict[str, str]:
    return {item.repo_id: item.revision for item in CATALOG}


def pinned_mlx_repos() -> frozenset[str]:
    """The pin is the MLX evidence for builds whose Hub card carries no mlx tag."""
    return frozenset(item.repo_id for item in CATALOG if item.platform == "darwin")


def verify_pinned_hashes(repo_id: str, files: Iterable[Any]) -> None:
    """Refuse a recommended download when the Hub lists a different file than the pin."""
    from server.modules.huggingface_partials import _lfs_sha256

    pins = {pin.name: pin for item in CATALOG if item.repo_id == repo_id for pin in item.files}
    for item in files:
        pin = pins.get(str(getattr(item, "rfilename", "")))
        if pin and (_lfs_sha256(item) != pin.sha256 or int(getattr(item, "size", 0) or 0) != pin.size):
            raise ValueError("おすすめモデルのファイルが固定した内容と一致しません。")


def _whole_gb(value: int | float | None) -> int | None:
    return round(value / GIB) if isinstance(value, (int, float)) and value > 0 else None


def _installed_ram_bytes() -> int | None:
    if sys.platform == "darwin":
        from server.modules.draft_runtime_probe import local_memory_gib

        gib = local_memory_gib()
        return int(gib * GIB) if gib else None
    if sys.platform == "win32":
        try:
            import ctypes

            kib = ctypes.c_ulonglong()
            if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kib)):
                return int(kib.value) * 1024
        except (AttributeError, OSError):
            pass
    return deps.physical_memory()[0]


def _nvidia_vram_bytes() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        from server.modules.windows_gpu import nvidia_vram_total_bytes

        return nvidia_vram_total_bytes()
    except (AttributeError, OSError, ValueError):
        return None


def detect_hardware() -> dict[str, Any]:
    return {
        "platform": sys.platform,
        "ramGb": _whole_gb(_installed_ram_bytes()),
        "nvidiaVramGb": _whole_gb(_nvidia_vram_bytes()),
        "appleSilicon": sys.platform == "darwin" and platform.machine() in {"arm64", "aarch64"},
    }


def _managed_dir(repo_id: str) -> Path:
    from server.modules.huggingface_models import _managed_target

    return _managed_target(repo_id)


def _registry_cards() -> list[dict[str, Any]]:
    return deps.read_llm_registry().get("cards") or []


def is_installed(entry: RecommendedModel) -> bool:
    """A managed card exists and its pinned weights are present at their pinned sizes."""
    target = _managed_dir(entry.repo_id)
    cards = _registry_cards()
    if not any(card.get("source") == "managed" and card.get("modelId") == target.name for card in cards):
        return False
    return all((target / pin.name).is_file() and (target / pin.name).stat().st_size == pin.size for pin in entry.files)


def recommendation(hardware: dict[str, Any] | None = None) -> dict[str, Any]:
    hardware = hardware or detect_hardware()
    tier = recommended_tier(hardware["platform"], ram_gb=hardware["ramGb"],
                            nvidia_vram_gb=hardware["nvidiaVramGb"], apple_silicon=hardware["appleSilicon"])
    entry = catalog_entry(hardware["platform"], tier)
    model = None if entry is None else {
        "tier": entry.tier, "repoId": entry.repo_id, "revision": entry.revision, "variant": entry.variant,
        "displayName": entry.display_name, "downloadBytes": entry.download_bytes, "installed": is_installed(entry),
    }
    return {"hardware": hardware, "tier": tier, "model": model}


@deps.app.get("/api/llm/recommended-model")
def get_recommended_local_llm() -> dict[str, Any]:
    return recommendation()
