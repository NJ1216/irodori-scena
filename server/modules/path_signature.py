"""Cheap change signature of a file or directory, used to skip repeated rescans."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def stat_signature(resolved: Path, stat: os.stat_result) -> dict[str, Any]:
    return {"path": str(resolved), "device": stat.st_dev, "inode": stat.st_ino,
            "size": stat.st_size, "modifiedNs": stat.st_mtime_ns}


def path_signature(path: Path) -> dict[str, Any] | None:
    """Resolved path plus device, inode, size and mtime, or None when the path is unreachable."""
    try:
        resolved = path.resolve(strict=True)
        return stat_signature(resolved, resolved.stat())
    except OSError:
        return None
