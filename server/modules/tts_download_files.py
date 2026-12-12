"""File-level helpers of the TTS installers: archive extraction, resumable download, sizing and publishing."""
from __future__ import annotations

import tarfile
import threading
from pathlib import Path
from typing import Any

from server.modules.download_stream import resumable_download


def safe_extract(archive: Path, destination: Path) -> Path:
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        roots = {Path(member.name).parts[0] for member in members if Path(member.name).parts}
        if len(roots) != 1:
            raise ValueError("エンジンarchiveのルートが一つではありません。")
        for member in members:
            relative = Path(member.name)
            if relative.is_absolute() or ".." in relative.parts or member.issym() or member.islnk():
                raise ValueError("エンジンarchiveに安全でないパスがあります。")
            resolved = (destination / relative).resolve()
            resolved.relative_to(destination.resolve())
        bundle.extractall(destination, filter="data")
    return destination / next(iter(roots))


def download_url(url: str, destination: Path, state: dict[str, Any], cancel: threading.Event) -> None:
    if destination.is_file():
        state.update(downloadedBytes=destination.stat().st_size, totalBytes=destination.stat().st_size, stage="downloaded")
        return
    partial = destination.with_suffix(destination.suffix + ".part")

    def opened(response: Any, offset: int) -> None:
        total = int(response.headers.get("Content-Length", "0")) + offset
        state.update(totalBytes=total, downloadedBytes=offset, stage="downloading")

    def advanced(size: int) -> None:
        state["downloadedBytes"] += size

    resumable_download(url, partial, cancel=cancel, on_open=opened, on_chunk=advanced)
    partial.replace(destination)


def tree_bytes(root: Path) -> int:
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


def publish_model_directory(model: Path, target: Path) -> None:
    """Atomically publish a first variant, then merge later shared-revision files."""
    if not target.exists():
        model.replace(target)
        return
    for source in model.rglob("*"):
        if source.is_file():
            destination = target / source.relative_to(model)
            destination.parent.mkdir(parents=True, exist_ok=True)
            source.replace(destination)
