"""Pinned llama.cpp versions on Windows.

The catalogue names one recommended version for new model cards and keeps earlier
recommendations under "retained", so a card bound to one of them keeps loading from
its installed folder and can be prepared again without a surprise upgrade.
"""
from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Iterable

_RUNTIME_ID = re.compile(r"^llama\.cpp-(.+)-(cuda|cpu)$")
_FOLDER = re.compile(r"^(b\d+)-(cuda|cpu)(\.old)?$")


def runtime_id(version: str, backend: str) -> str:
    return f"llama.cpp-{version}-{backend}"


def version_spec(manifest: dict[str, Any], version: str | None = None) -> dict[str, Any] | None:
    if version in (None, manifest["version"]):
        return manifest
    for item in manifest.get("retained", []):
        if item.get("version") == version:
            return {**item, "required": manifest["required"]}
    return None


def parse_version(identifier: str | None) -> str | None:
    match = _RUNTIME_ID.match(identifier or "")
    return match.group(1) if match else None


def ready(path: Path) -> bool:
    return (path / ".ready").is_file() and (path / "llama-server.exe").is_file()


def installed_versions(root: Path, backend: str) -> list[str]:
    """Ready versions for one backend, newest build first."""
    found = [match.group(1) for path in (root.iterdir() if root.is_dir() else [])
             if (match := _FOLDER.match(path.name)) and not match.group(3) and match.group(2) == backend
             and ready(path)]
    return sorted(found, key=lambda value: int(value[1:]), reverse=True)


def bound_version(manifest: dict[str, Any], root: Path, identifier: str | None, backend: str) -> str:
    """The version a card loads: its saved one, else (legacy ids) the newest installed one."""
    saved = parse_version(identifier)
    if saved:
        return saved
    installed = installed_versions(root, backend)
    return installed[0] if installed else manifest["version"]


def remove_unreferenced(root: Path, keep: Iterable[str]) -> list[str]:
    """Delete version folders no card uses; a folder still in use cannot be renamed and stays."""
    kept, removed = set(keep), []
    for path in sorted(root.iterdir()) if root.is_dir() else []:
        match = _FOLDER.match(path.name)
        if path.name.startswith(".remove-"):
            shutil.rmtree(path, ignore_errors=True)
        if not match or match.group(1) in kept:
            continue
        doomed = root / f".remove-{uuid.uuid4().hex}"
        try:
            path.replace(doomed)
        except OSError:
            continue
        shutil.rmtree(doomed, ignore_errors=True)
        removed.append(path.name)
    return removed
