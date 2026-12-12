"""Cap a local Ollama context by this machine's memory and the model's KV layout (GGUF keys from /api/show)."""
from __future__ import annotations

import urllib.parse
from typing import Any

from server.registry import deps
from server.modules.draft_runtime_probe import _ollama_json
from server.modules.local_context_capacity import KvLayout, kv_layout_from_gguf, memory_context_ceiling, safety_bytes
from server.modules.omlx_hot_cache import tts_reserve_bytes

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _model_entry(listing: dict[str, Any], model: str) -> dict[str, Any]:
    for item in listing.get("models", []):
        if isinstance(item, dict) and str(item.get("name") or item.get("model") or "") == model:
            return item
    return {}


def _bytes(item: dict[str, Any], key: str) -> int:
    value = item.get(key)
    return value if isinstance(value, int) and value > 0 else 0


def memory_ceiling(layout: KvLayout, snapshot: dict[str, Any], *, weights: int, loaded: int, loaded_vram: int,
                   tts_reserve: int) -> int | None:
    """Context ceiling from a memory snapshot. Unified memory: the whole free memory. A discrete GPU: the model and
    its KV inside VRAM when the weights fit there (KV past VRAM makes Ollama put layers on the CPU, which is slow);
    RAM plus VRAM only when the weights alone do not fit in VRAM anyway. A loaded copy of the model counts as free,
    since a reload gives it back."""
    if snapshot.get("kind") != "split":
        return memory_context_ceiling(layout, total=snapshot.get("totalBytes"), available=_add(
            snapshot.get("availableBytes"), loaded), model_bytes=weights, reserve_bytes=tts_reserve)
    ram, vram = snapshot.get("ram") or {}, snapshot.get("vram") or {}
    vram_total, vram_free = vram.get("totalBytes"), _add(vram.get("availableBytes"), loaded_vram)
    if isinstance(vram_total, int) and isinstance(vram_free, int) and weights + safety_bytes(vram_total) < vram_free:
        return memory_context_ceiling(layout, total=vram_total, available=vram_free, model_bytes=weights)
    totals, free = (ram.get("totalBytes"), vram_total), (ram.get("availableBytes"), vram.get("availableBytes"))
    if not all(isinstance(value, int) for value in (*totals, *free)):
        return None
    return memory_context_ceiling(layout, total=sum(totals), available=sum(free) + loaded, model_bytes=weights,
                                  reserve_bytes=tts_reserve)


def _add(value: Any, extra: int) -> int | None:
    return value + extra if isinstance(value, int) else None


def ollama_context_cap(request: Any) -> int | None:
    """Largest standard context that fits; None for a remote server, an unknown layout or unknown memory.

    A model that is already loaded gives its whole footprint back on reload, so its /api/ps size counts as free.
    """
    root = deps.ollama_api_root(request.base_url)
    if urllib.parse.urlparse(root).hostname not in LOCAL_HOSTS:
        return None
    try:
        headers = deps.request_headers(request.api_key)
        show = _ollama_json(f"{root}/api/show", method="POST", body={"model": request.model}, headers=headers)
        layout = kv_layout_from_gguf(show.get("model_info") or {})
        if layout is None:
            return None
        weights = _bytes(_model_entry(_ollama_json(f"{root}/api/tags", headers=headers), request.model), "size")
        running = _model_entry(_ollama_json(f"{root}/api/ps", headers=headers), request.model)
        snapshot = deps.memory_snapshot()
    except (OSError, ValueError):
        return None
    if not weights:
        return None
    return memory_ceiling(layout, snapshot, weights=weights, loaded=_bytes(running, "size"),
                          loaded_vram=_bytes(running, "size_vram"), tts_reserve=tts_reserve_bytes())


deps.register(__name__, ["ollama_context_cap"])
