"""Resumable partial-download bookkeeping and range probing shared by Hugging Face file downloads."""
from __future__ import annotations

import hashlib
import json
import threading
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from server.modules.atomic_files import write_json_atomic

HASH_CHUNK_BYTES = 8 * 1024 * 1024


class RangeUnsupportedError(Exception):
    pass


def write_partial_manifest(path: Path, size: int, revision: str, completed: list[int]) -> None:
    write_json_atomic(path, {"size": size, "revision": revision, "completed": completed}, indent=None, ensure_ascii=True, trailing_newline=False)


def partial_progress(partial: Path) -> int:
    manifest = partial.with_suffix(partial.suffix + ".json")
    if manifest.is_file():
        try:
            return sum(max(0, int(value)) for value in json.loads(manifest.read_text()).get("completed", []))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return 0
    return partial.stat().st_size if partial.is_file() else 0


def require_range_support(url: str, token: str | None) -> None:
    headers = {"Range": "bytes=0-0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
        if getattr(response, "status", 200) != 206:
            raise RangeUnsupportedError


def load_parallel_progress(partial: Path, manifest: Path, file_size: int,
                            revision: str, segments: list[tuple[int, int]]) -> list[int]:
    completed = [0] * len(segments)
    if manifest.is_file():
        try:
            saved = json.loads(manifest.read_text())
            valid = saved.get("size") == file_size and saved.get("revision") == revision
            if valid and len(saved.get("completed", [])) == len(segments):
                return [min(int(value), segments[index][1]) for index, value in enumerate(saved["completed"])]
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return completed
    if partial.is_file() and partial.stat().st_size < file_size:
        legacy_size = partial.stat().st_size
        return [max(0, min(size, legacy_size - offset)) for offset, size in segments]
    return completed


def parallel_segments(file_size: int, parallelism: int, minimum: int) -> list[tuple[int, int]]:
    segment_size = max(minimum, (file_size + parallelism - 1) // parallelism)
    return [(offset, min(segment_size, file_size - offset)) for offset in range(0, file_size, segment_size)]


def _lfs_sha256(item: Any) -> str | None:
    lfs = getattr(item, "lfs", None)
    value = lfs.get("sha256") if isinstance(lfs, dict) else getattr(lfs, "sha256", None)
    return str(value).lower() if value else None


def _verified_file(path: Path, size: int, sha256: str | None, cancel: threading.Event,
                   verified: Callable[[int], None]) -> bool:
    """A finished file is kept only when its size, and its SHA-256 when the Hub lists one, match.

    `verified(bytes)` reports the bytes hashed so far, so a long check shows progress.
    """
    if not size or not path.is_file() or path.stat().st_size != size:
        return False
    if not sha256:
        return True
    digest = hashlib.sha256()
    hashed = 0
    with path.open("rb") as stream:
        while chunk := stream.read(HASH_CHUNK_BYTES):
            if cancel.is_set():
                raise InterruptedError
            digest.update(chunk)
            hashed += len(chunk)
            verified(hashed)
    return digest.hexdigest() == sha256


def resume_plan(root: Path, files: Iterable[Any], revision: str, cancel: threading.Event,
                state: dict[str, Any], *, parallelism: int, minimum: int) -> tuple[int, list[Any]]:
    """Return the bytes a download really keeps and the files it still has to fetch.

    Progress starts from these kept bytes, so it never begins above zero for data that is fetched
    again and never passes the total. A finished file that fails verification is fetched again from
    the start; a partial file counts only the segments the range downloader resumes. While a finished
    file is verified, `state` names it as the current file and its verified bytes advance the progress.
    """
    kept, pending = 0, []
    state["downloadedBytes"] = 0
    for item in files:
        destination = root / item.rfilename
        partial = destination.with_name(f"{destination.name}.part")
        manifest = partial.with_suffix(partial.suffix + ".json")
        size = int(item.size or 0)
        state["currentFile"] = item.rfilename

        def verified(hashed: int, base: int = kept) -> None:
            state["downloadedBytes"] = base + min(hashed, size)

        if _verified_file(destination, size, _lfs_sha256(item), cancel, verified):
            kept += size
            state["downloadedBytes"] = kept
            partial.unlink(missing_ok=True)
            manifest.unlink(missing_ok=True)
            continue
        pending.append(item)
        if size >= minimum:
            segments = parallel_segments(size, parallelism, minimum)
            kept += sum(load_parallel_progress(partial, manifest, size, revision, segments))
        elif partial.is_file():
            kept += min(partial.stat().st_size, size) if size else partial.stat().st_size
        state["downloadedBytes"] = kept
    return kept, pending
