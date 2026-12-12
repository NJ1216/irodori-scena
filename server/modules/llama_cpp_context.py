from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, BinaryIO, Callable

from server.registry import deps
from server.modules.local_context_capacity import KvLayout, kv_layout_from_gguf
from server.modules.value_checks import is_int

LLAMA_CONTEXT_TIERS = (65536, 32768, 16384, 8192)
START_CONTEXT = 32768  # a start without a larger job need; jobs needing more restart once (never to shrink)
SAFETY_BYTES = 2 * 1024**3
KV_BYTES_PER_TOKEN = 128 * 1024  # only when the GGUF metadata lacks the KV layout


class GgufMetadataError(ValueError):
    pass


def _read_exact(source: BinaryIO, size: int) -> bytes:
    value = source.read(size)
    if len(value) != size:
        raise GgufMetadataError("GGUFメタデータが途中で切れています。")
    return value


def _integer(source: BinaryIO, size: int, *, signed: bool = False) -> int:
    return int.from_bytes(_read_exact(source, size), "little", signed=signed)


def _string(source: BinaryIO) -> str:
    size = _integer(source, 8)
    if size > 16 * 1024**2:
        raise GgufMetadataError("GGUFメタデータの文字列が大きすぎます。")
    try:
        return _read_exact(source, size).decode("utf-8")
    except UnicodeDecodeError as error:
        raise GgufMetadataError("GGUFメタデータの文字列が不正です。") from error


def _value(source: BinaryIO, value_type: int, *, depth: int = 0) -> Any:
    if depth > 4:
        raise GgufMetadataError("GGUFメタデータの配列が深すぎます。")
    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    if value_type == 8:
        return _string(source)
    if value_type == 9:
        item_type, count = _integer(source, 4), _integer(source, 8)
        if count > 10_000_000:
            raise GgufMetadataError("GGUFメタデータの配列が大きすぎます。")
        return [_value(source, item_type, depth=depth + 1) for _ in range(count)]
    size = sizes.get(value_type)
    if size is None:
        raise GgufMetadataError(f"未対応のGGUFメタデータ型です: {value_type}")
    raw = _read_exact(source, size)
    if value_type in {6, 12}:
        return struct.unpack("<f" if value_type == 6 else "<d", raw)[0]
    return int.from_bytes(raw, "little", signed=value_type in {1, 3, 5, 11})


def _read_metadata(path: Path, wanted: Callable[[str], bool]) -> dict[str, Any]:
    """Read only GGUF header metadata; tensor payloads are never loaded."""
    with path.open("rb") as source:
        if _read_exact(source, 4) != b"GGUF":
            raise GgufMetadataError("GGUFファイルの識別子が不正です。")
        version = _integer(source, 4)
        if version not in {2, 3}:
            raise GgufMetadataError(f"未対応のGGUFバージョンです: {version}")
        _integer(source, 8)  # tensor count
        metadata_count = _integer(source, 8)
        if metadata_count > 1_000_000:
            raise GgufMetadataError("GGUFメタデータ件数が大きすぎます。")
        values: dict[str, Any] = {}
        for _ in range(metadata_count):
            key = _string(source)
            value_type = _integer(source, 4)
            value = _value(source, value_type)
            if key == "general.architecture" or wanted(key):
                values[key] = value
    return values


def read_gguf_context_limit(path: Path) -> int | None:
    values = _read_metadata(path, lambda key: key.endswith(".context_length"))
    architecture = values.get("general.architecture")
    context = values.get(f"{architecture}.context_length") if isinstance(architecture, str) else None
    return context if is_int(context, 1) else None


def model_context_limit(metadata: dict[str, Any]) -> int | None:
    value = metadata.get("modelContextLimit")
    if is_int(value, 1):
        return value
    files = metadata.get("files") or ([metadata["path"]] if metadata.get("path") else [])
    return read_gguf_context_limit(Path(str(files[0]))) if files else None


def _kv_key(key: str) -> bool:
    return ".attention." in key or key.endswith((".block_count", ".embedding_length"))


def model_kv_layout(metadata: dict[str, Any]) -> KvLayout | None:
    """KV layout from the first GGUF file's header; None when unreadable or incomplete."""
    files = metadata.get("files") or ([metadata["path"]] if metadata.get("path") else [])
    try:
        return kv_layout_from_gguf(_read_metadata(Path(str(files[0])), _kv_key)) if files else None
    except (OSError, GgufMetadataError):
        return None


def available_memory_bytes(backend: str) -> int | None:
    snapshot = deps.memory_snapshot()
    if backend == "cuda" and snapshot.get("kind") == "split":
        value = (snapshot.get("vram") or {}).get("availableBytes")
    elif snapshot.get("kind") == "split":
        value = (snapshot.get("ram") or {}).get("availableBytes")
    else:
        value = snapshot.get("availableBytes")
    return value if is_int(value, 0) else None


def select_context_size(metadata: dict[str, Any], backend: str, manual_limit: int | None = None,
                        *, available_bytes: int | None = None, required: int | None = None) -> int:
    """32,768 (or the smallest size above a larger job need), within the model, manual and memory limits."""
    model_limit = model_context_limit(metadata)
    hard_limits = [value for value in (manual_limit, model_limit) if is_int(value)]
    ceiling = min([LLAMA_CONTEXT_TIERS[0], *hard_limits])
    target = max(START_CONTEXT, next((tier for tier in reversed(LLAMA_CONTEXT_TIERS) if tier >= (required or 0)),
                                     LLAMA_CONTEXT_TIERS[0]))
    candidates = [tier for tier in LLAMA_CONTEXT_TIERS if tier <= min(ceiling, target)]
    if not candidates:
        raise MemoryError(f"モデルまたは手動上限のContext {ceiling:,} は最小割当 8,192 を満たしません。")
    memory = available_memory_bytes(backend) if available_bytes is None else available_bytes
    if memory is None:
        return candidates[-1]
    # GGUF disk size is not a CUDA VRAM requirement: llama.cpp may offload
    # layers to system RAM. Let its fit pass make the authoritative decision.
    if backend == "cuda":
        return candidates[0]
    model_bytes = metadata.get("diskBytes")
    if not is_int(model_bytes):
        return candidates[-1]
    layout = model_kv_layout(metadata) or KvLayout(KV_BYTES_PER_TOKEN, 0)
    usable = memory - model_bytes - SAFETY_BYTES
    for tier in candidates:
        if usable >= layout.fixed_bytes + tier * layout.bytes_per_token:
            return tier
    raise MemoryError(
        f"{backend.upper()}メモリが不足しています。モデル {model_bytes / 1e9:.1f} GB と"
        f"安全余白 {SAFETY_BYTES / 1e9:.1f} GBを除くと、Context 8,192 を確保できません。"
    )


def keep_running_context(running: Any, required: int | None, manual: int | None, started_manual: int | None) -> bool:
    """Keep the running llama.cpp of the same model (raise-only): a call without a need (pronunciation, model tests,
    the load route) never restarts it to a smaller size; a need it already holds never restarts it either. Only a
    changed manual limit, or a need above the running size, lets the caller select (and maybe restart) again."""
    if not is_int(running) or manual != started_manual:
        return False
    return required is None or (is_int(required) and running >= required)


def fallback_contexts(selected: int) -> list[int]:
    return [tier for tier in LLAMA_CONTEXT_TIERS if tier <= selected]


deps.register(__name__, ["available_memory_bytes", "fallback_contexts", "model_context_limit",
                         "keep_running_context", "read_gguf_context_limit", "select_context_size"])
