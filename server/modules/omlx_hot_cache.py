"""Decide the built-in oMLX hot cache when SCENA starts the runtime for a model.

Inputs are read once, before the model loads (the runtime is stopped, so the
measured free memory still contains the model's future footprint, which is
subtracted). A resident TTS worker is already inside the measured free memory;
a TTS model that is not resident gets a reserve, because on Mac the TTS worker
is prepared next to the loaded LLM after an AI draft. The memory guard
(safe/balanced/aggressive) caps the share of RAM the cache may take.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from server.registry import deps
from server.modules.omlx_hot_cache_sizing import (
    GIB, JOB_PROMPT_TOKENS, SMALL_CACHE_BYTES, HotCacheDecision, MemoryInputs, describe, kv_block_profile, kv_token_layout,
    size_hot_cache,
)
from server.modules.local_context_capacity import memory_context_ceiling

OMLX_CONTEXT_MAXIMUM = 32768  # the old 128 GB tier; the per-call fit decides below it

LOGGER = logging.getLogger(__name__)
TTS_WORKING_SET_FACTOR = 1.3  # [assumption] loaded TTS weights plus activations versus files on disk
DEFAULT_TTS_RESERVE = 3 * GIB  # when the selected TTS model's size is unknown
_LOCK = threading.Lock()
_CURRENT: HotCacheDecision | None = None
_MEASURED: tuple[str | None, str, int | None, int | None, int] | None = None  # model, guard, total, available, tts


def _model_dir(model_id: str) -> Path | None:
    for root in (deps.LOCAL_LLM_ROOT / "models", deps.LOCAL_LLM_ROOT / "discovery"):
        candidate = root / model_id
        if (candidate / "config.json").is_file():
            return candidate
    return None


def _weights_bytes(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(item.stat().st_size for item in path.rglob("*.safetensors") if item.is_file())


def _folder_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def _catalog_bytes(model_id: str) -> int:
    try:
        card = next((item for item in deps.read_llm_registry()["cards"] if item.get("modelId") == model_id), None)
    except Exception:  # an unreadable registry falls back to the folder size
        return 0
    value = ((card or {}).get("localMetadata") or {}).get("diskBytes")
    return value if isinstance(value, int) and value > 0 else 0


def _model_bytes(model_id: str, directory: Path | None) -> int:
    """Weights on disk; without *.safetensors, the catalog's diskBytes, else the whole folder."""
    weights = _weights_bytes(directory) if directory else 0
    if weights > 0:
        return weights
    return _catalog_bytes(model_id) or (_folder_bytes(directory) if directory else 0)


def _read_config(directory: Path | None) -> dict[str, Any]:
    if directory is None:
        return {}
    try:
        value = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _mtp_bytes(settings: dict[str, Any]) -> int:
    if not settings.get("mtp"):
        return 0
    value = deps.mtp_asset_status().get("diskBytes")
    return value if isinstance(value, int) and value > 0 else 0


def tts_reserve_bytes() -> int:
    """Room for the TTS worker that may load next to the LLM; 0 when it is already resident."""
    try:
        if deps.memory_ownership().get("ttsResident"):
            return 0
        model = (deps.selected_tts_runtime() or {}).get("model") or {}
        path = model.get("path")
        size = _weights_bytes(Path(path)) if path and Path(path).exists() else 0
        if model.get("codecPath") and Path(model["codecPath"]).exists():
            size += _weights_bytes(Path(model["codecPath"]))
    except Exception:  # an unreadable selection must not block the LLM: reserve the default
        return DEFAULT_TTS_RESERVE
    return int(size * TTS_WORKING_SET_FACTOR) if size > 0 else DEFAULT_TTS_RESERVE


def _job_tokens(settings: dict[str, Any]) -> int:
    limit = settings.get("contextLimit")
    return min(JOB_PROMPT_TOKENS, limit) if isinstance(limit, int) and limit > 0 else JOB_PROMPT_TOKENS


def _size(model_id: str | None, settings: dict[str, Any], guard: str,
          measured: tuple[int | None, int | None, int]) -> tuple[HotCacheDecision, MemoryInputs]:
    directory = _model_dir(model_id) if model_id else None
    profile = kv_block_profile(_read_config(directory))
    model_bytes = (_model_bytes(model_id, directory) if model_id else 0) + _mtp_bytes(settings)
    memory = MemoryInputs(measured[0], measured[1], model_bytes, measured[2])
    return size_hot_cache(profile, memory, guard, _job_tokens(settings)), memory


def decide_hot_cache(model_id: str | None, settings: dict[str, Any], guard: str) -> tuple[HotCacheDecision, str]:
    """Size the cache for one runtime start (memory measured now) and log the size and the reason."""
    global _CURRENT, _MEASURED
    total, available = deps.physical_memory()
    tts = tts_reserve_bytes()
    decision, memory = _size(model_id, settings, guard, (total, available, tts))
    message = f"{describe(decision, guard, memory)}; model={model_id}"
    LOGGER.info(message)
    with _LOCK:
        _CURRENT, _MEASURED = decision, (model_id, guard, total, available, tts)
    return decision, message


def hot_cache_needs_restart(model_id: str | None, settings: dict[str, Any], guard: str) -> bool:
    """Recompute for changed settings (context limit, MTP) of the running model.

    The running runtime already holds the model, so free memory measured now would count it twice;
    the measurement taken before it loaded is reused. True only when the chosen size changes.
    """
    with _LOCK:
        current, measured = _CURRENT, _MEASURED
    if current is None or measured is None or measured[:2] != (model_id, guard):
        return True
    decision, _memory = _size(model_id, settings, guard, measured[2:])
    if decision.bytes != current.bytes:
        LOGGER.info("SCENA hot cache: settings changed the size (%d -> %d bytes); restarting the runtime",
                    current.bytes, decision.bytes)
        return True
    return False


def omlx_context_ceiling(model_id: str | None, settings: dict[str, Any]) -> int | None:
    """Largest standard context whose KV fits next to the model, its hot cache and the TTS reserve; None if unknown.

    Uses the memory measured before this model loaded when it is the running one (measuring now would count the
    loaded weights twice), else the memory now. oMLX grows the KV on demand, so this only bounds what a call may ask.
    """
    directory = _model_dir(model_id) if model_id else None
    layout = kv_token_layout(_read_config(directory))
    if layout is None or not model_id:
        return None
    guard = str(settings.get("memoryGuard") or "safe")
    with _LOCK:
        measured = _MEASURED
    if measured is not None and measured[:2] == (model_id, guard):
        total, available, tts = measured[2:]
    else:
        (total, available), tts = deps.physical_memory(), tts_reserve_bytes()
    decision, memory = _size(model_id, settings, guard, (total, available, tts))
    return memory_context_ceiling(layout, total=total, available=available, model_bytes=memory.model_bytes,
                                  reserve_bytes=tts + decision.bytes, maximum=OMLX_CONTEXT_MAXIMUM)


def current_hot_cache_bytes() -> int:
    """The cap the running runtime was started with (small default before the first start)."""
    with _LOCK:
        return _CURRENT.bytes if _CURRENT is not None else SMALL_CACHE_BYTES
